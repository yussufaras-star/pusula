"""iyzico / Lidio ödemesi ↔ banka girişi: sağlayıcının "ödendi" dediği para bankaya düştü mü?

Sağlayıcı satışı ödediği gün bekleyen tahsilattan düşer; banka hareketi gelmezse
para ne alacakta ne bankada görünür. Eşleşmeyen ödeme "bankaya yolda" alacağı
olarak kalır, LATE_DAYS geçince Cliq'e bildirilir.

Banka tarafı: Kuveyt Ana Hesap gelen havaleleri. iyzico açıklaması "iyzi_<gün>…",
Lidio "Gönderen= LİDİO ÖDEME HİZMETLERİ". Bir havale ardışık birkaç ödeme gününü
(hafta sonu) toplu getirebilir.
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Mapping, Sequence
from datetime import date, datetime, timedelta
from decimal import Decimal
from typing import Any

import psycopg

from pusula.db.models import FinReceivable, TransitPayout
from pusula.finance.statement import _fold
from pusula.config import panel_url
from pusula.metrics import TZ

logger = logging.getLogger(__name__)

BANK_KEY = {"iyzico": "iyzi", "lidio": "lidio"}  # katlanmış açıklamada aranır
SOURCE_LABEL = {"iyzico": "iyzico", "lidio": "Lidio"}
WINDOW_DAYS = 14  # bu kadar gün önceki ödemelere bakılır
EARLY_DAYS = 1  # banka kaydı ödeme gününden bir gün önce düşebilir
LAG_DAYS = 4  # en geç bu kadar gün sonra
LATE_DAYS = 3  # bu kadar gün geçip bankada yoksa havada
MAX_BATCH = 3  # tek havalede en çok bu kadar ödeme günü
TOLERANCE = Decimal("1")


def unmatched(
    payouts: Mapping[date, Decimal], inflows: Sequence[tuple[date, Decimal]], since: date, today: date
) -> list[TransitPayout]:
    """Bankada karşılığı bulunmayan ödeme günleri (eskiden yeniye)."""
    open_ = sorted((d, a) for d, a in payouts.items() if since <= d <= today and a > 0)
    used = [False] * len(open_)

    def fits(i: int, day: date) -> bool:
        d = open_[i][0]
        return not used[i] and d - timedelta(days=EARLY_DAYS) <= day <= d + timedelta(days=LAG_DAYS)

    for day, amount in sorted(inflows):
        for i in range(len(open_)):
            total = Decimal("0")
            run = []
            for j in range(i, min(i + MAX_BATCH, len(open_))):
                if not fits(j, day):
                    break
                run.append(j)
                total += open_[j][1]
                if abs(total - amount) <= TOLERANCE:
                    for k in run:
                        used[k] = True
                    break
            if run and used[run[0]]:
                break
    late = today - timedelta(days=LATE_DAYS)
    return [TransitPayout(day=d, amount=a.quantize(Decimal("0.01")), late=d <= late) for (d, a), u in zip(open_, used) if not u]


def bank_inflows(conn: psycopg.Connection, source: str, since: date) -> list[tuple[date, Decimal]]:
    """AŞ banka hesaplarına sağlayıcıdan gelen havaleler."""
    rows = conn.execute(
        "SELECT t.booked_at, t.amount, t.description FROM fin_transactions t"
        " JOIN fin_accounts a ON a.id = t.account_id"
        " WHERE a.company_id = 'tr' AND a.type = 'bank' AND t.amount > 0 AND t.booked_at >= %s",
        (since,),
    ).fetchall()
    key = BANK_KEY[source]
    return [(r[0], Decimal(r[1])) for r in rows if key in _fold(r[2])]


def with_transit(
    conn: psycopg.Connection, row: FinReceivable, payouts: Mapping[date, Decimal], today: date
) -> FinReceivable:
    """Bekleyen tahsilat satırına bankaya düşmeyen ödemeleri ekler."""
    since = today - timedelta(days=WINDOW_DAYS)
    inflows = bank_inflows(conn, row.source, since - timedelta(days=EARLY_DAYS))
    transit = unmatched(payouts, inflows, since, today)
    total = sum((t.amount for t in transit), Decimal("0"))
    return row.model_copy(update={"in_transit": total.quantize(Decimal("0.01")), "transit": transit})


def _money(value: Decimal) -> str:
    return f"{value:,.2f} ₺".replace(",", "X").replace(".", ",").replace("X", ".")


def notify(conn: psycopg.Connection, now: datetime, send: Callable[..., Any]) -> int:
    """Bugünün satırında geç kalmış ödeme varsa günde bir kez Cliq'e yazar."""
    from pusula.finance.alerts import recipients

    users = recipients()
    if not users:
        return 0
    today = now.astimezone(TZ).date()
    rows = conn.execute(
        "SELECT id, source, transit FROM fin_receivables WHERE as_of = %s AND notified_at IS NULL"
        " AND jsonb_path_exists(transit, '$[*] ? (@.late == true)')",
        (today,),
    ).fetchall()
    if not rows:
        return 0
    table = [
        {"Kaynak": SOURCE_LABEL[source], "Ödeme günü": f"{date.fromisoformat(t['day']):%d.%m}", "Tutar": _money(Decimal(t["amount"]))}
        for _, source, transit in rows
        for t in transit
        if t["late"]
    ]
    text = f"*Bankaya düşmeyen tahsilat* · sağlayıcı ödedi, {LATE_DAYS}+ gündür Kuveyt Ana Hesap'ta görünmüyor"
    panel = panel_url()
    if panel:
        text += f" · [Bilanço]({panel.rstrip('/')}/#/finans/bilanco)"
    send(
        text,
        users,
        card={"title": f"Havadaki tahsilat · {today:%d.%m.%Y}", "theme": "modern-inline"},
        slides=[{"type": "table", "title": f"Eşleşmeyen ödeme · {len(table)}", "data": {"headers": ["Kaynak", "Ödeme günü", "Tutar"], "rows": table}}],
    )
    conn.execute("UPDATE fin_receivables SET notified_at = %s WHERE id = ANY(%s)", (now, [r[0] for r in rows]))
    return len(table)
