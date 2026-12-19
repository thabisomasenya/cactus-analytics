"""Generate a deliberately messy sales file for demos and tests."""
import csv
import random
from datetime import date, timedelta

random.seed(7)
provinces = ["Gauteng", "gauteng ", "GAUTENG", "Western Cape", "western cape", "KwaZulu-Natal", "KZN",
             "Eastern Cape", "Limpopo", ""]
products = [("Solar Geyser", 8999), ("Inverter 5kW", 15499), ("Battery 10kWh", 32999),
            ("Panel 450W", 2499), ("Install Service", 4500)]
channels = ["Online", "Store", "Reseller"]
start = date(2025, 1, 1)
rows = []
for i in range(1, 601):
    d = start + timedelta(days=random.randint(0, 540))
    prod, price = random.choice(products)
    qty = random.choices([1, 2, 3, 4, 10], [50, 25, 12, 8, 5])[0]
    amount = price * qty * random.uniform(0.9, 1.0)
    fmt = random.random()
    if fmt < 0.4:
        amount_s = f"R{amount:,.2f}"
    elif fmt < 0.6:
        amount_s = f"R {amount:,.2f}".replace(",", " ")
    elif fmt < 0.95:
        amount_s = f"{amount:.2f}"
    else:
        amount_s = ""
    date_s = d.strftime(random.choice(["%Y-%m-%d", "%d/%m/%Y", "%d %b %Y"]))
    rows.append({
        "Order ID": f"ORD-{10000 + i}",
        "Order Date": date_s,
        "Province": random.choice(provinces),
        "Product": prod,
        "Channel": random.choice(channels),
        "Qty": qty,
        "Amount": amount_s,
        "Repeat Customer": random.choice(["Yes", "No", "yes", "N", "Y"]),
    })
rows += random.sample(rows, 12)  # duplicates
with open("sample_data/solar_sales_messy.csv", "w", newline="") as f:
    w = csv.DictWriter(f, fieldnames=list(rows[0]))
    w.writeheader()
    w.writerows(rows)
print(len(rows), "rows")
