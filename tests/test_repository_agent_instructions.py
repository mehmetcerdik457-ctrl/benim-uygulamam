from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_repository_agent_and_copilot_instructions_exist():
    root = (ROOT / "AGENTS.md").read_text(encoding="utf-8")
    copilot = (ROOT / ".github/copilot-instructions.md").read_text(encoding="utf-8")
    for name in ("scope.yaml", "SECURITY.md"):
        assert (ROOT / name).is_file()
        assert name in root and name in copilot
    assert "../AGENTS.md" in copilot


def test_local_model_instructions_are_path_scoped():
    instructions = ROOT / ".github/instructions/local-model.instructions.md"
    header, frontmatter, body = instructions.read_text(encoding="utf-8").split("---", 2)
    assert not header.strip()
    assert frontmatter.strip() == 'applyTo: "local-model/**"'
    assert body.strip()
    assert (ROOT / "local-model/locale-proof.mjs").is_file()
    assert (ROOT / "local-model/browser-proof.mjs").is_file()
