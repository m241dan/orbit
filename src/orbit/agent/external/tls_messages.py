from orbit.protocol.transport import KEY_READABLE as KEY_READABLE

MISSING_FILE = (
    "The TLS mode is missing a file. tls = {mode!r} needs {key}: set {key} in [server] or pass"
    " --{flag}."
)

NOT_LOOPBACK = (
    "Plaintext is for loopback alone. orbit serve won't listen on {host} without TLS: pass"
    " --tls tls with --cert and --key, or set tls in [server]; or listen on 127.0.0.1 and reach"
    " it through an SSH tunnel."
)

UNREADABLE = "A TLS file can't be read. {path}: {reason}; check the path in [server] or the flag."

KEY_MISMATCH = (
    "The certificate and key don't match. {key} isn't the private key of {cert}: give the key"
    " the certificate was made for, or make a new certificate for the key."
)

EXPIRED = (
    "The server certificate has expired. {cert} was valid from {not_before} to {not_after}:"
    " renew it and restart orbit serve."
)

NOT_YET_VALID = (
    "The server certificate isn't valid yet. {cert} is valid from {not_before} to {not_after}:"
    " check this machine's clock, or make a certificate valid from now."
)

EXPIRING = (
    "The server certificate expires soon. {cert} is valid until {not_after}: renew it and"
    " restart orbit serve before then."
)

CLIENT_CERT_REQUIRED = (
    "A client showed no certificate. Under tls = 'mtls' each client needs a certificate"
    " {client_ca} signed: make it one and pass it to orbit-tui chat with --cert and --key."
)

CLIENT_CERT_UNTRUSTED = (
    "A client's certificate isn't signed by the client CA. Under tls = 'mtls' clients need a"
    " certificate {client_ca} signed: sign the client's with it, or set client_ca to the CA"
    " that signed it."
)

REVOKED = (
    "The client's certificate is revoked. Its fingerprint {fingerprint} is in [server] revoked:"
    " give the client a new certificate, or remove the fingerprint to admit it again."
)

LOCAL_NO_CA = (
    "Local discovery won't work without a CA. orbit-tui chat on this machine can't verify {cert}"
    " without the CA that signed it: set ca in [server] to its file, or join with orbit-tui chat"
    " --connect and --ca."
)

LOCAL_NO_HOSTNAME = (
    "Local discovery won't work with this certificate. {cert} names none of {names}, by which"
    " orbit-tui chat on this machine would connect: add one as a subject alternative name, or join"
    " with orbit-tui chat --connect by a name it gives."
)

ALL = (
    MISSING_FILE,
    NOT_LOOPBACK,
    UNREADABLE,
    KEY_READABLE,
    KEY_MISMATCH,
    EXPIRED,
    NOT_YET_VALID,
    EXPIRING,
    CLIENT_CERT_REQUIRED,
    CLIENT_CERT_UNTRUSTED,
    REVOKED,
    LOCAL_NO_CA,
    LOCAL_NO_HOSTNAME,
)
