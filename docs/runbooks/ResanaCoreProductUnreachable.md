# ResanaCoreProductUnreachable

**What it means.** A product's MCP server has not answered Core for 5 minutes. The assistant does not
see that product's tools and tells people that the product cannot be reached. The rest of Core works.

Core asks a product only when somebody uses the assistant, so the value is the last answer each Core
process got. A product that is back stays at 0 until the next request that needs its tools.

**Check**

1. The staff dashboard (`/admin`), "Products and the assistant": the product's last answer and its time.
2. Core's log: `mcp.product_list_failed` names the product and the error.
3. The address Core uses is the `mcp.url` of the product's manifest. A wrong address or a
   network policy looks the same as a product that is down.

**Fix**

- Start or roll back the product, or correct its address and restart Core, which registers the
  manifests at start.
- Send the assistant one message that needs the product: the value returns to 1.
