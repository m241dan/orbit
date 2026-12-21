---
type: concept
title: Certificates with openssl
description: Making the CA, the server certificate and client certificates with openssl rather than orbit certs.
---

# Certificates with openssl

Or make the CA and the server's certificate with openssl, naming
the server's hostname (here `orbit.example.lan`, and its address) as a subject alternative name,
which clients check. The CA must say it signs certificates (`keyUsage`), or clients refuse the
server's certificate. With Ed25519 keys:

```sh
mkdir -p ~/.config/orbit/tls && cd ~/.config/orbit/tls
# The CA: keep ca-key.pem secret, ideally off the server; ca.pem goes to every client.
openssl req -x509 -newkey ed25519 -nodes -days 3650 -subj "/CN=orbit CA" \
  -addext "keyUsage=critical,keyCertSign,cRLSign" -keyout ca-key.pem -out ca.pem
# The server's key and certificate, signed by the CA.
openssl req -newkey ed25519 -nodes -subj "/CN=orbit.example.lan" \
  -keyout server-key.pem -out server.csr
openssl x509 -req -in server.csr -CA ca.pem -CAkey ca-key.pem -days 365 -out server.pem \
  -extfile <(printf "subjectAltName=DNS:orbit.example.lan,IP:192.168.1.20\nextendedKeyUsage=serverAuth")
chmod 600 ca-key.pem server-key.pem
cd -
orbit serve --tls tls --cert ~/.config/orbit/tls/server.pem \
  --key ~/.config/orbit/tls/server-key.pem --host 0.0.0.0
```

With ECDSA P-256 keys, for a browser or load balancer in front that needs them, each `openssl req`
takes `-newkey ec -pkeyopt ec_paramgen_curve:P-256` in place of `-newkey ed25519`:

```sh
openssl req -x509 -newkey ec -pkeyopt ec_paramgen_curve:P-256 -nodes -days 3650 \
  -subj "/CN=orbit CA" -addext "keyUsage=critical,keyCertSign,cRLSign" \
  -keyout ca-key.pem -out ca.pem
openssl req -newkey ec -pkeyopt ec_paramgen_curve:P-256 -nodes -subj "/CN=orbit.example.lan" \
  -keyout server-key.pem -out server.csr
```

To make a client certificate with openssl, signed by the CA above (which may serve as
`client_ca` too), make its key on the client and sign its request on the machine holding
`ca-key.pem` (for P-256, `-newkey ec -pkeyopt ec_paramgen_curve:P-256` again):

```sh
# On the client: its key, which never leaves it, and a request to sign.
mkdir -p ~/.config/orbit/tls && cd ~/.config/orbit/tls
openssl req -newkey ed25519 -nodes -subj "/CN=laptop" -keyout laptop-key.pem -out laptop.csr
chmod 600 laptop-key.pem
# On the CA's machine, given laptop.csr: the certificate, sent back to the client.
openssl x509 -req -in laptop.csr -CA ca.pem -CAkey ca-key.pem -days 365 -out laptop.pem \
  -extfile <(printf "extendedKeyUsage=clientAuth")
# Its fingerprint, as orbit serve shows it.
openssl x509 -in laptop.pem -noout -fingerprint -sha256
```

The server keeps `server.pem`, `server-key.pem` and `ca.pem` (as `client_ca`); each client keeps
its own `laptop.pem` and `laptop-key.pem` and a copy of `ca.pem` to verify the server by. Only
certificates and requests travel, never a key; `ca-key.pem` is best kept off both. Serve and
connect with:

```sh
orbit serve --tls mtls --cert server.pem --key server-key.pem --client-ca ca.pem --host 0.0.0.0
orbit-tui chat --connect wss://orbit.example.lan:7433/ --ca ca.pem --cert laptop.pem --key laptop-key.pem
```
