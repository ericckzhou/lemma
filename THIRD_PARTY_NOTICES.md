# Third-party software

Lemma's source distribution and wheel contain Lemma code. Python dependencies
are installed separately and retain their own licenses and notices.

| Direct dependency | License in the locked package |
| --- | --- |
| [MCP Python SDK](https://github.com/modelcontextprotocol/python-sdk) | MIT |
| [HTTPX](https://github.com/encode/httpx) | BSD-3-Clause |
| [Pydantic](https://github.com/pydantic/pydantic) | MIT |
| [regex](https://github.com/mrabarnett/mrab-regex/blob/hg/LICENSE.txt) | Apache-2.0 for additions and alterations and CNRI Python 1.6 terms for the inherited engine |

The lock also resolves [certifi](https://github.com/certifi/python-certifi/blob/master/LICENSE)
with MPL-2.0-covered certificate data, and on Windows it resolves
[pywin32](https://github.com/mhammond/pywin32) with separate component notices.
MCP's PyJWT crypto extra brings in cryptography, whose package offers Apache-2.0
or BSD-3-Clause. See the installed wheels' license files for their exact terms.

The package includes an inference client. Strata, other inference servers, model
weights and benchmark assets are outside the distribution. Their own terms
apply when obtained separately.
