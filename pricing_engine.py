import json
import os
import pandas as pd

PRICING_RULES_PATH = "pricing_rules.json"


def load_pricing_rules() -> dict:
    if os.path.exists(PRICING_RULES_PATH):
        try:
            with open(PRICING_RULES_PATH, "r", encoding="utf-8") as f:
                data = json.load(f)
            if isinstance(data, dict):
                return data
        except Exception:
            pass
    return {}


def save_pricing_rule(product_id: int, rule: dict):
    data = load_pricing_rules()
    data[str(int(product_id))] = rule
    with open(PRICING_RULES_PATH, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)


def delete_pricing_rule(product_id: int):
    data = load_pricing_rules()
    data.pop(str(int(product_id)), None)
    with open(PRICING_RULES_PATH, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)


def compute_floor_price(cost: float, shipping: float, commission_pct: float, min_margin_pct: float) -> float:
    """
    Net Kar = Fiyat * (1 - komisyon) - (maliyet + kargo)
    Net Kar / Fiyat >= min_margin  =>  Fiyat >= (maliyet + kargo) / (1 - komisyon - min_margin)
    """
    c = max(0.0, float(cost))
    s = max(0.0, float(shipping))
    comm = max(0.0, min(0.60, float(commission_pct) / 100.0))
    margin = max(0.0, min(0.60, float(min_margin_pct) / 100.0))
    denom = max(0.05, 1.0 - comm - margin)
    return round((c + s) / denom, 2)


def compute_net_profit(price: float, cost: float, shipping: float, commission_pct: float) -> tuple[float, float]:
    if not price or price <= 0:
        return 0.0, 0.0
    comm = max(0.0, float(commission_pct) / 100.0)
    net = float(price) * (1.0 - comm) - (float(cost) + float(shipping))
    margin_pct = (net / float(price)) * 100.0
    return round(net, 2), round(margin_pct, 1)


def evaluate_pricing_rule(product_id: int, rule: dict, summary_df: pd.DataFrame) -> dict:
    """
    Verilen urun ve kural icin rakiplerin canli fiyat/stok durumuna gore
    Onerilen Fiyat, Taban Fiyat, Net Kar ve Aksiyon Rozeti uretir.
    """
    cost = float(rule.get("cost", 0.0))
    shipping = float(rule.get("shipping", 0.0))
    comm_pct = float(rule.get("commission_pct", 18.0))
    min_margin_pct = float(rule.get("min_margin_pct", 15.0))
    strategy = str(rule.get("strategy", "En Ucuz Rakibin Alt\u0131nda Kal"))
    delta_tl = float(rule.get("delta_tl", 1.0))
    premium_pct = float(rule.get("premium_pct", 5.0))
    oos_boost_on = bool(rule.get("oos_boost_on", True))
    oos_boost_pct = float(rule.get("oos_boost_pct", 6.0))

    floor_price = compute_floor_price(cost, shipping, comm_pct, min_margin_pct)

    my_row = summary_df[summary_df["product_id"] == int(product_id)]
    cur_price = None
    prod_name = f"#{product_id}"
    platform = "-"
    if not my_row.empty:
        prod_name = str(my_row["\u00dcr\u00fcn Ad\u0131"].iloc[0])
        platform = str(my_row["Platform"].iloc[0])
        if pd.notna(my_row["G\u00fcncel Fiyat (TL)"].iloc[0]):
            cur_price = float(my_row["G\u00fcncel Fiyat (TL)"].iloc[0])

    comps = summary_df[summary_df["product_id"] != int(product_id)].dropna(subset=["G\u00fcncel Fiyat (TL)"]).copy()
    if comps.empty:
        rec = max(floor_price, cur_price) if cur_price else floor_price
        net_tl, net_pct = compute_net_profit(rec, cost, shipping, comm_pct)
        return {
            "product_id": int(product_id),
            "\u00dcr\u00fcn": prod_name,
            "Platform": platform,
            "Mevcut Fiyat": cur_price,
            "En Ucuz Rakip": None,
            "Pazar Medyan\u0131": None,
            "Taban Fiyat": floor_price,
            "\u00d6nerilen Fiyat": rec,
            "Net K\u00e2r (TL)": net_tl,
            "Net Marj (%)": net_pct,
            "Aksiyon": "Rakip Verisi Yok",
            "Gerek\u00e7e": "Taban fiyat baz al\u0131nd\u0131.",
        }

    oos_mask = comps["Stok"].astype(str).str.contains("T\u00fckendi|Yok|D\u0131\u015f\u0131", case=False, na=False)
    active_comps = comps[~oos_mask]
    oos_comps = comps[oos_mask]

    ref_pool = active_comps if not active_comps.empty else comps
    min_comp = float(ref_pool["G\u00fcncel Fiyat (TL)"].min())
    med_comp = float(ref_pool["G\u00fcncel Fiyat (TL)"].median())

    # En ucuz rakip stok disi kaldiysa firsat tespiti
    cheapest_overall = float(comps["G\u00fcncel Fiyat (TL)"].min())
    oos_opportunity = (not oos_comps.empty) and (
        active_comps.empty or cheapest_overall < min_comp
    )

    # Stratejiye gore ham hedef fiyat
    if strategy == "En Ucuz Rakibin Alt\u0131nda Kal":
        target = max(1.0, min_comp - delta_tl)
    elif strategy == "En Ucuz Rakibi E\u015fitle":
        target = min_comp
    elif strategy == "Pazar Medyan\u0131n\u0131 Hedefle":
        target = med_comp
    else:  # Premium Konum
        target = med_comp * (1.0 + premium_pct / 100.0)

    reason_parts = [f"Strateji: {strategy}"]
    if oos_boost_on and oos_opportunity:
        target = target * (1.0 + oos_boost_pct / 100.0)
        reason_parts.append(f"En ucuz rakip stok d\u0131\u015f\u0131 (+%{oos_boost_pct:.0f} f\u0131rsat zamm\u0131)")

    target = round(target, 2)

    # Taban fiyat korumasi
    floor_hit = False
    if target < floor_price:
        rec = floor_price
        floor_hit = True
        reason_parts.append(f"Min. %{min_margin_pct:.0f} marj korumas\u0131 devreye girdi")
    else:
        rec = target

    net_tl, net_pct = compute_net_profit(rec, cost, shipping, comm_pct)

    # Aksiyon etiketi
    if floor_hit:
        action = "Taban Korumas\u0131 (\u0130nme)"
    elif oos_boost_on and oos_opportunity and (cur_price is None or rec > cur_price + 1.0):
        action = "Fiyat Art\u0131r (Stok F\u0131rsat\u0131)"
    elif cur_price is None:
        action = "Yeni Fiyat Uygula"
    elif rec < cur_price - 1.0:
        action = f"Fiyat D\u00fc\u015f\u00fcr ({rec - cur_price:+.0f} TL)"
    elif rec > cur_price + 1.0:
        action = f"Fiyat Art\u0131r ({rec - cur_price:+.0f} TL)"
    else:
        action = "Fiyat \u0130deal"

    return {
        "product_id": int(product_id),
        "\u00dcr\u00fcn": prod_name,
        "Platform": platform,
        "Mevcut Fiyat": cur_price,
        "En Ucuz Rakip": round(min_comp, 2),
        "Pazar Medyan\u0131": round(med_comp, 2),
        "Taban Fiyat": floor_price,
        "\u00d6nerilen Fiyat": rec,
        "Net K\u00e2r (TL)": net_tl,
        "Net Marj (%)": net_pct,
        "Aksiyon": action,
        "Gerek\u00e7e": " | ".join(reason_parts),
    }
