BEGIN;
CREATE TABLE schema4.request_nonces (
  device_id varchar(80) NOT NULL,
  nonce varchar(32) NOT NULL,
  used_at timestamptz NOT NULL DEFAULT now(),
  PRIMARY KEY(device_id,nonce)
);
REVOKE ALL ON schema4.request_nonces FROM PUBLIC;
GRANT INSERT(device_id,nonce), SELECT(device_id,nonce) ON schema4.request_nonces TO omega_core_service;
COMMIT;
