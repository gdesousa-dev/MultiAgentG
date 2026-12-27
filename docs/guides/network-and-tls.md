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
  `tests/multiagentg/test_sonda_proxy.py`, and the reason the opposite case is tested
  too: a public destination still goes through the proxy, the exclusion is not a blanket
  disable.
- **The brains** have no exclusion of their own today. If a brain endpoint lives on this
  machine, say so in the environment, with the same value the automation runner already
  forces for the processes it starts (`infrastructure/automatizaciones/ejecutor.py:113`):

  ```bash
  export NO_PROXY="127.0.0.1,localhost,::1"
  ```

  Without it, a local brain behind a workstation proxy fails with a connection error that
  names the proxy, not Ollama.

## Private destinations

What is read for the model (`webfetch`, a fetch from `execute`, an instruction URL,
a reference) goes to public addresses only. Refused by default: this machine, the
link and the metadata services, private, carrier-grade NAT and unique-local
networks, and everything else that is not a public address, however it is written
(IPv6 forms that carry an IPv4 address, decimal, hexadecimal, octal and short
spellings, a final dot, `localhost` and names under it). It is judged before the
request, on every redirect and on the address the connection is opened to, so a
name that changes its answer is not followed; one refused answer among several
refuses them all.

Behind a proxy of the environment the proxy resolves the name and connects: an
address written in the URL and a name that resolves here to a refused one are still
refused, but **a name only the proxy resolves is the proxy's to judge**.

The product downloads no image a message names: an image URL travels to the brain's
provider. MCP servers are covered in [mcp-depth.md](mcp-depth.md).

The user, and nobody else, writes which private destinations the reads made for the
model may reach, in the `prefs.toml` of the state folder:

```toml
[web]
private_destinations = ["192.168.1.20", "10.8.0.0/24", "nas.home.arpa"]
```

| Entry | What it opens |
|---|---|
| an address or a network | its addresses |
| the name of a host, whole and with no wildcard | the private addresses it resolves to; never this machine, a link-local address or a metadata service, because whoever answers for the name could point it there |
| `localhost` | this machine |
| an address of this machine, of the link or of a metadata service, or a network inside theirs | that address. A wider network (`0.0.0.0/0`) does not open them |

An entry has no scheme, port or path. A list with an entry that is not valid allows
nothing and says so in the log. `PUT /api/prefs` does not write it: it is edited by
hand.

- **A project** that declares `[web]` is refused with its whole `prefs.toml`.
- **A plugin, an agent definition or a skill** has no place to declare it.
- **The model**: the gate protects the file in every mode, as it does the
  `settings.json` of the store, where the user's MCP servers live, and it refuses
  the model's `mag mcp add`, `remove`, `auth` and `logout`. That refusal of the `mag mcp`
  commands is a simple check of the command's text, not a sandbox: do not rely on it as
  a security boundary. The same check refuses the model's `mag service start` and `restart`,
  which print the service's credentials.
- **The administrator** can only take away ([managed-config.md](managed-config.md)).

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