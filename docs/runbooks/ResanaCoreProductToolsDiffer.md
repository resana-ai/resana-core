# ResanaCoreProductToolsDiffer

**What it means.** A product's MCP server and the manifest Core registered do not agree. Either the
server offers a tool that the manifest does not name, the manifest names one that the server does
not offer, or a tool is described differently than when Core first saw it after the registration.

People are safe: a tool that is not named runs freely only if the server marks it as reading, and a
changed tool always waits for a person. The assistant is slower and asks more often than it should.

**Check**

1. The staff dashboard (`/admin`), "Products and the assistant", names the tools.
2. Core's log: `mcp.tools_differ_from_manifest` lists up to 20 names of each kind.

**Fix**

- Read what the tool does now. Name it in the product's `deploy/resana/product.yaml` with its class
  (`read`, `write`, `outward` or `critical`) and copy the file to Core's `deploy/products/`.
- Register the product again: restart Core, which registers all manifests at start. The value
  returns to 0 after the next request that needs the product's tools.
- If nobody can explain the change, treat the product as compromised and stop it first.
