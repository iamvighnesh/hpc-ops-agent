"""Compare OpenCost's node prices with Azure's public price list. Used by deploy/aks.sh.

Usage: prices.py < FILE, with node_total_hourly_cost lines from OpenCost's metrics.
"""

import json
import re
import sys
import urllib.error
import urllib.parse
import urllib.request


def list_price(region: str, size: str, spot: bool) -> float | None:
    """Return the hourly Linux price of a VM size, or None when the list has none."""
    query = (
        "serviceName eq 'Virtual Machines' and priceType eq 'Consumption' "
        f"and armRegionName eq '{region}' and armSkuName eq '{size}'"
    )
    url = "https://prices.azure.com/api/retail/prices?" + urllib.parse.urlencode({"$filter": query})
    with urllib.request.urlopen(url, timeout=30) as response:
        items = json.load(response)["Items"]
    for item in items:
        # Cloud Services is another product with the same size names and higher prices.
        if any(other in item["productName"] for other in ("Windows", "Cloud Services")):
            continue
        if "Low Priority" in item["skuName"]:
            continue
        if ("Spot" in item["skuName"]) == spot:
            return float(item["retailPrice"])
    return None


def main() -> None:
    for line in sys.stdin:
        labels = dict(re.findall(r'(\w+)="([^"]*)"', line))
        price = float(line.split("}")[1].split()[0])
        # AKS puts the pool in the node's name: aks-POOL-12345678-vmss000000
        spot = labels["node"].startswith("aks-spot-")
        try:
            expected = list_price(labels["region"], labels["instance_type"], spot)
            shown = "has no price" if expected is None else f"{expected:.4f}"
        except urllib.error.URLError as err:
            shown = f"not reachable: {err.reason}"
        print(f"{labels['node']}  {labels['instance_type']}  OpenCost {price:.4f}  Azure {shown}")


if __name__ == "__main__":
    main()
