# Network and TLS: how outbound requests leave a corporate network

Two paths leave the machine, and neither has a proxy setting of its own: both read the
environment, as the transports they are built on do.

| Path | Code | What it reads |
|---|---|---|
| The probe of `mag health` and of model discovery | `src/multiagentg/infrastructure/brain_health/sonda.py` | `urllib`, and therefore the proxy variables of the environment (`_abridor`, "proxies del entorno") |
| The brains (every completion, streaming included) | `src/multiagentg/infrastructure/brain_profiles/litellm_transport.py` | the HTTP client of the LLM transport, which reads the same variables |

There is no other outbound traffic: no telemetry to third parties ships with the product
(ADR-0007), and the interface is served on loopback.

## Proxy variables

| Variable | Meaning |
|---|---|
| `HTTP_PROXY` / `http_proxy` | proxy for `http://` destinations |
| `HTTPS_PROXY` / `https_proxy` | proxy for `https://` destinations |
| `ALL_PROXY` / `all_proxy` | proxy for any scheme the two above do not name |
| `NO_PROXY` / `no_proxy` | comma-separated hosts that must NOT go through the proxy; `*` disables the proxy for everything |

The names are case-insensitive and both spellings work, as in the environment itself. A
proxy URL may carry credentials, percent-encoded as in the rest of a URL:

```bash
export HTTP_PROXY="http://usuario:p%40ssw0rd@proxy.empresa.test:3128"
export HTTPS_PROXY="$HTTP_PROXY"
```

`mag doctor` prints the section **network and TLS** with exactly this reading: which
variables are set, which proxies `urllib` resolves from them (`scheme -> proxy`), which CA
bundle a TLS call would use, and the loopback rule. The password of a proxy URL never
appears there: the report masks it, so pasting the output of `mag doctor` into a ticket
does not hand out the account.

## The mandatory loopback exclusion

A request to **this machine never goes through the proxy**. Ollama on `127.0.0.1:11434`
is the product's normal case: handing that request to a corporate proxy both fails to
reach it (the proxy resolves `localhost` on its own machine) and exposes the profile's key
to a third party on the way.

- **The probe** (`mag health`, model discovery) guarantees it: the destination is resolved
  first, and when it is this machine the request is sent direct, with no proxy handler at
  all. It is decided by what the host resolves to, not by the text of the URL, so a name
  that points at `127.0.0.1` is excluded the same way. Covered by
  `tests/multiagentg/test_red_transporte.py`, and the reason the opposite case is tested
  too: a public destination still goes through the proxy, the exclusion is not a blanket
  disable.
- **The brains** have no exclusion of their own today. If a brain endpoint lives on this
  machine, say so in the environment:

  ```bash
  export NO_PROXY="localhost,127.0.0.1,::1"
  ```

  Without it, a local brain behind a workstation proxy fails with a connection error that
  names the proxy, not Ollama. (The automation runner already forces `NO_PROXY` for the
  processes it starts, `infrastructure/automatizaciones/ejecutor.py:113`; that is the same
  rule applied to scheduled work.)

## A private CA (TLS inspection)

A corporate TLS-inspecting proxy re-signs `https://` with its own root CA, which the
interpreter's default store does not know. Both transports honour one variable, already,
with no code change:

| Variable | Effect |
|---|---|
| `SSL_CERT_FILE` | the PEM bundle a TLS call verifies with |
| `SSL_CERT_DIR` | a directory of hashed CA certificates, instead |

```bash
export SSL_CERT_FILE="/etc/mag/corp-ca-bundle.pem"
```

`ssl.create_default_context()` reads it in the probe
(`src/multiagentg/infrastructure/brain_health/sonda.py`), and the HTTP client of the
brains reads the same variable. **The bundle replaces the default store**: it has to
contain the corporate root *and* the public roots the public endpoints still need, so
concatenate the system bundle if the same machine calls both:

```bash
cat /etc/ssl/certs/ca-certificates.crt corp-root.pem > corp-ca-bundle.pem
```

`mag doctor` says which bundle is in effect and where it comes from.

## When the inspecting proxy rejects the endpoint

The signature is unmistakable: the same endpoint that fails from inside the network works
from outside, and the error is a verification failure — `certificate verify failed` /
`CERTIFICATE_VERIFY_FAILED`, not a timeout and not a refused connection. Two fixes, in
order:

1. **Trust the inspecting proxy.** Ask the network team for the proxy's root CA (PEM) and
   point `SSL_CERT_FILE` at a bundle that contains it plus the public roots. This is the
   fix for a workstation that has to keep working behind the proxy.
2. **Take the endpoint out of the proxy's path.** Add its host to `NO_PROXY`
   (`NO_PROXY=cerebro.empresa.test`) so the request goes direct. Only valid when the
   endpoint is reachable without the proxy, and it does not survive a network change.

There is deliberately no third fix: neither transport offers an "ignore certificate
errors" switch, and a product that ships one disables TLS for everyone who sets it by
mistake.

## Verifying a setup

```bash
mag doctor     # the network and TLS section: variables, effective proxies, CA bundle
mag health     # the real probe of every brain through the real path
```

`mag doctor` reports the configuration; `mag health` proves it end to end, because the
probe is the same code the product uses when it talks to the brain.