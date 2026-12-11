"""Explicit, checksum-pinned local multilingual sentence embeddings."""
from pathlib import Path
import hashlib
import os
import stat

from backend.retrieval import RetrievalDenied

MODEL_ID = "intfloat/multilingual-e5-small@614241f622f53c4eeff9890bdc4f31cfecc418b3/onnx-int8"
DIMENSIONS = 384
MODEL_FILE = "model_qint8_avx512_vnni.onnx"
ASSETS = {
    MODEL_FILE: (118346824, "dd476dd0c2514e9b9be83aeb3853fac0763e0bdf4a71645407587d77c48a2d88"),
    "tokenizer.json": (17082730, "0b44a9d7b51c3c62626640cda0e2c2f70fdacdc25bbbd68038369d14ebdf4c39"),
}


def _verified_asset(directory, name):
    size, checksum = ASSETS[name]
    try:
        fd = os.open(Path(directory) / name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(fd, "rb") as handle:
            info = os.fstat(handle.fileno())
            if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_size != size:
                raise RetrievalDenied("embedding assets unavailable")
            data = handle.read(size + 1)
    except OSError:
        raise RetrievalDenied("embedding assets unavailable") from None
    if len(data) != size or hashlib.sha256(data).hexdigest() != checksum:
        raise RetrievalDenied("embedding asset verification failed")
    return data


class E5Embedding:
    """CPU-only, no downloader and no runtime code from the model repository."""

    dimensions = DIMENSIONS
    model_id = MODEL_ID

    def __init__(self, directory):
        model = _verified_asset(directory, MODEL_FILE)
        tokenizer = _verified_asset(directory, "tokenizer.json")
        try:
            import numpy as np
            import onnxruntime as ort
            from tokenizers import Tokenizer

            self._np = np
            self._tokenizer = Tokenizer.from_str(tokenizer.decode("utf-8"))
            self._tokenizer.no_padding()
            self._tokenizer.no_truncation()
            options = ort.SessionOptions()
            options.intra_op_num_threads = 2
            options.inter_op_num_threads = 1
            self._session = ort.InferenceSession(model, sess_options=options, providers=["CPUExecutionProvider"])
            self._inputs = {item.name for item in self._session.get_inputs()}
            if self._inputs not in ({"input_ids", "attention_mask"}, {"input_ids", "attention_mask", "token_type_ids"}):
                raise ValueError("unexpected model input")
        except Exception:
            raise RetrievalDenied("local embedding runtime unavailable") from None

    def embed(self, text, *, query):
        try:
            np = self._np
            encoded = self._tokenizer.encode(("query: " if query else "passage: ") + text)
            if not 1 <= len(encoded.ids) <= 512:
                raise RetrievalDenied("embedding token limit exceeded")
            ids = np.asarray([encoded.ids], dtype=np.int64)
            mask = np.asarray([encoded.attention_mask], dtype=np.int64)
            inputs = {"input_ids": ids, "attention_mask": mask}
            if "token_type_ids" in self._inputs:
                inputs["token_type_ids"] = np.asarray([encoded.type_ids], dtype=np.int64)
            hidden, = self._session.run(["last_hidden_state"], inputs)
            if hidden.shape != (1, len(encoded.ids), self.dimensions):
                raise ValueError("unexpected embedding shape")
            vector = (hidden[0] * mask[0, :, None]).sum(axis=0)
            norm = np.linalg.norm(vector)
            if not np.isfinite(norm) or norm <= 0:
                raise ValueError("invalid embedding norm")
            return (vector / norm).tolist()
        except RetrievalDenied:
            raise
        except Exception:
            raise RetrievalDenied("local embedding failed") from None
