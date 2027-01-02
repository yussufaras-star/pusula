"""Gözcü: Pusula'nın sürekli tutarlılık denetimi.

Saatlik veri akışının sonunda çalışır (scripts/gozcu.py). Her kontrol o anki
sorunları döner; sorun anahtarla gozcu_alerts tablosuna yazılır. Yeni (ya da
kapanıp yeniden açılan) sorun yöneticiye tek Cliq mesajıyla gider; artık
görülmeyen sorun kendiliğinden kapanır. Kontroller yeni kural icat etmez:
finans uyarıları, tazelik ve eşleşme fonksiyonlarını tek yerde toplar.
Bir kontrol hata verirse o da bir sorun olarak yazılır, diğerleri sürer.
"""

from __future__ import annotations

import logging
import os
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta
from decimal import Decimal
from typing import Any
from zoneinfo import ZoneInfo

from psycopg.rows import dict_row

from pusula.config import get_org_id, panel_url
from pusula.finance import analytics, store
from pusula.finance.fx import FxTable, load_fx
from pusula.freshness import FRESHNESS_THRESHOLDS, is_mesai

log = logging.getLogger(__name__)

TZ = ZoneInfo("Europe/Istanbul")
SEVERITIES = ("kritik", "uyari")
RUN_SOURCE = "gozcu"
ZERO = Decimal("0")

# Üretici ödemesi bankadan çıktıktan bu kadar gün sonra Rexven bakiyesi düşmüş olmalı
PRODUCER_LAG_DAYS = 2
PRODUCER_WINDOW_DAYS = 10
# Ödenen tutarın en az bu payı kadar düşüş beklenir (yeni siparişler bakiyeyi artırır)
PRODUCER_DROP_SHARE = Decimal("0.5")
PAYOUT_SCAN_STALE_DAYS = 3
FINANCE_SYNC_STALE_HOURS = 14  # senkron 08/12/16/20; gece boşluğu 12 saat
UNCATEGORIZED_DAYS = 30
UNCATEGORIZED_USD = Decimal("10000")
TRANSFER_DAYS = 60
TRANSFER_GRACE_DAYS = 7
LOAN_PENDING_DAYS = 7
# Mentor canlı: yerel saatlik iş 09:30–19:30; görüntü bundan eskiyse gelmiyor sayılır
MENTOR_SNAPSHOT_STALE = timedelta(minutes=90)
MENTOR_LIVE_FROM = time(10, 45)
MENTOR_LIVE_UNTIL = time(20, 30)
MENTOR_CLOSED_BY = time(10, 0)  # günlük iş 09:00
MENTOR_MOVE_DAYS = 14
# SatıCan merdiveni: hatırlatma sabah bir kez; arama penceresinde bu kadar süre arama yoksa uyarı
SATICAN_REMIND_AT = time(9, 30)
SATICAN_IDLE = timedelta(hours=2)
SATICAN_IDLE_FROM, SATICAN_IDLE_UNTIL = time(11, 30), time(20, 30)

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS gozcu_alerts (
    key          text PRIMARY KEY,
    area         text NOT NULL,
    severity     text NOT NULL CHECK (severity IN ('kritik', 'uyari')),
    title        text NOT NULL,
    detail       text NOT NULL DEFAULT '',
    first_seen   timestamptz NOT NULL DEFAULT now(),
    last_seen    timestamptz NOT NULL DEFAULT now(),
    resolved_at  timestamptz,
    notified_at  timestamptz
);
ALTER TABLE gozcu_alerts ENABLE ROW LEVEL SECURITY;
"""


def ensure_schema(conn: Any) -> None:
    row = conn.execute("SELECT to_regclass('gozcu_alerts')").fetchone()
    if row is None or row[0] is None:
        conn.execute(SCHEMA_SQL)


@dataclass(frozen=True)
class Finding:
    key: str
    area: str  # finans | satis | gozcu
    severity: str  # kritik | uyari
    title: str
    detail: str = ""


def _usd(value: Decimal) -> str:
    return f"{value.quantize(Decimal('1')):,} $".replace(",", ".")


@dataclass
class Ctx:
    conn: Any
    now: datetime
    _cache: dict[str, Any] = field(default_factory=dict)

    @property
    def today(self) -> date:
        return self.now.date()

    def _get(self, key: str, load: Callable[[], Any]) -> Any:
        if key not in self._cache:
            self._cache[key] = load()
        return self._cache[key]

    @property
    def accounts(self) -> list[Any]:
        return self._get("accounts", lambda: store.load_accounts(self.conn))

    @property
    def txs(self) -> list[Any]:
        since = self.today - timedelta(days=TRANSFER_DAYS)
        return self._get("txs", lambda: store.load_transactions(self.conn, since, self.today))

    @property
    def fx(self) -> FxTable:
        return self._get("fx", lambda: load_fx(self.conn, self.today - timedelta(days=TRANSFER_DAYS)))

    @property
    def wallets(self) -> list[Any]:
        return self._get("wallets", lambda: store.load_wallets(self.conn))


# --- kontroller --------------------------------------------------------------------------


def check_producer_payouts(ctx: Ctx) -> list[Finding]:
    """Bankadan çıkan üretici ödemesi Rexven üretici bakiyesinden düşüldü mü (şirket başına)."""
    out: list[Finding] = []
    first = ctx.today - timedelta(days=PRODUCER_WINDOW_DAYS)
    last = ctx.today - timedelta(days=PRODUCER_LAG_DAYS)
    for company in sorted({t.company_id for t in ctx.txs if t.category_id == "uretici"}):
        paid = [t for t in ctx.txs
                if t.company_id == company and t.category_id == "uretici" and t.amount < 0 and first <= t.booked_at <= last]
        if not paid:
            continue
        total = sum((ctx.fx.to_usd(-t.amount, t.currency, t.booked_at) for t in paid), ZERO)
        start = min(t.booked_at for t in paid)
        feed = sorted((w for w in ctx.wallets if w.company_id == company and w.kind == "producer" and w.source == "rexven" and w.active),
                      key=lambda w: w.as_of)
        before = [w for w in feed if w.as_of < start]
        after = [w for w in feed if w.as_of > last]
        if not before or not after:
            continue
        drop = ctx.fx.to_usd(before[-1].balance, before[-1].currency, before[-1].as_of) - ctx.fx.to_usd(
            after[-1].balance, after[-1].currency, after[-1].as_of)
        if drop < total * PRODUCER_DROP_SHARE:
            out.append(Finding(
                f"uretici_yansimadi:{company}", "finans", "kritik",
                f"{company.upper()}: bankadan çıkan üretici ödemesi Rexven'de düşülmedi",
                f"{start:%d.%m}–{last:%d.%m} arası bankadan {_usd(total)} üretici ödemesi çıktı; Rexven üretici bakiyesi "
                f"{before[-1].as_of:%d.%m}'den bu yana {_usd(max(drop, ZERO))} düştü. Bilanço bu tutarı iki kez sayıyor "
                f"(nakit azaldı, borç azalmadı). Rexven'de üretici cüzdanından düşülmeli.",
            ))
    return out


def check_finance_alerts(ctx: Ctx) -> list[Finding]:
    """Finans uyarılarında karar bekleyenler ve Rexven üretici taraması."""
    out: list[Finding] = []
    row = ctx.conn.execute(
        "SELECT count(*), min(created_at) FROM fin_alerts WHERE kind = 'uretici' AND status = 'acik'"
    ).fetchone() if _has_table(ctx.conn, "fin_alerts") else None
    if row and row[0]:
        out.append(Finding("fin_alerts:uretici", "finans", "uyari",
                           f"{row[0]} üretici ödemesi Rexven'de karşılıksız",
                           "Finans › Genel › Uyarılar'da Güven / Riskli kararı bekliyor."))
    if _has_table(ctx.conn, "fin_payout_scans"):
        scanned = ctx.conn.execute("SELECT min(scanned_until) FROM fin_payout_scans").fetchone()
        if scanned and scanned[0] and ctx.now - scanned[0] > timedelta(days=PAYOUT_SCAN_STALE_DAYS):
            out.append(Finding("fin_payout_scan", "finans", "uyari", "Rexven üretici ödeme taraması eski",
                               f"Son tarama {scanned[0].astimezone(TZ):%d.%m.%Y}; bankadan çıkan üretici ödemeleri "
                               f"Rexven kayıtlarıyla eşleştirilemiyor (tarama NetBird bağlantısıyla yerelde çalışır)."))
    return out


def check_balances(ctx: Ctx) -> list[Finding]:
    """Banka senkron hatası, eski bakiye ve Rexven günlük beslemesi."""
    out: list[Finding] = []
    alerts = analytics.overview_alerts(ctx.accounts, [], [], ctx.fx, ctx.now)
    for a in alerts.sync_errors:
        out.append(Finding(f"senkron_hata:{a.id}", "finans", "kritik", f"{a.name}: banka senkronu hata veriyor",
                           str(a.sync_error or "")[:300]))
    for a in alerts.stale:
        last = analytics.last_update(a)
        out.append(Finding(f"bakiye_eski:{a.id}", "finans", "uyari", f"{a.name}: bakiye eski",
                           f"Son güncelleme {last.astimezone(TZ):%d.%m.%Y %H:%M}" if last else "Hiç güncellenmedi"))
    for f in analytics.stale_feeds(ctx.wallets, store.load_receivables(ctx.conn), ctx.today):
        out.append(Finding(f"besleme_eski:{f.company_id}:{f.label}", "finans", "uyari",
                           f"{f.company_id.upper()} {f.label}: Rexven günlük toplamı eski", f"Son gün {f.as_of:%d.%m.%Y}"))
    last_sync = store.last_sync_run(ctx.conn)
    if last_sync is None or ctx.now - last_sync > timedelta(hours=FINANCE_SYNC_STALE_HOURS):
        out.append(Finding("finans_senkron", "finans", "kritik", "Finans senkronu çalışmıyor",
                           f"Son çalışma {last_sync.astimezone(TZ):%d.%m.%Y %H:%M}" if last_sync else "Hiç çalışmadı"))
    return out


def check_categories(ctx: Ctx) -> list[Finding]:
    since = ctx.today - timedelta(days=UNCATEGORIZED_DAYS)
    loose = [t for t in ctx.txs
             if t.booked_at >= since and not t.category_id and not t.counterparty_company_id and not t.user_edited_at]
    total = sum((ctx.fx.to_usd(abs(t.amount), t.currency, t.booked_at) for t in loose), ZERO)
    if total < UNCATEGORIZED_USD:
        return []
    return [Finding("kategorisiz", "finans", "uyari", f"Son {UNCATEGORIZED_DAYS} günde {len(loose)} kategorisiz hareket",
                    f"Toplam {_usd(total)}; gelir tablosu ve vergi kârı eksik kalır. Finans › Hesaplar'dan kural ekleyin.")]


def check_transfers(ctx: Ctx) -> list[Finding]:
    um = analytics.unmatched_transfers(ctx.txs, ctx.fx)
    cutoff = ctx.today - timedelta(days=TRANSFER_GRACE_DAYS)
    rows = [t for t in (*um.outgoing, *um.incoming) if t.booked_at <= cutoff]
    if not rows:
        return []
    total = sum((ctx.fx.to_usd(abs(t.amount), t.currency, t.booked_at) for t in rows), ZERO)
    return [Finding("transfer_eslesmedi", "finans", "uyari", f"{len(rows)} şirketler arası transfer eşleşmedi",
                    f"{TRANSFER_GRACE_DAYS} günden eski, toplam {_usd(total)}; karşı şirkette giriş/çıkış yok.")]


def check_fx(ctx: Ctx) -> list[Finding]:
    _ = [ctx.fx.to_usd(t.amount, t.currency, t.booked_at) for t in ctx.txs]
    missing = sorted(ctx.fx.missing)
    if not missing:
        return []
    return [Finding("kur_eksik", "finans", "uyari", "Kur eksik", "USD'ye çevrilemeyen: " + ", ".join(missing[:10]))]


def check_loans(ctx: Ctx) -> list[Finding]:
    if not _has_table(ctx.conn, "fin_seller_loans"):
        return []
    row = ctx.conn.execute(
        "SELECT count(*) FROM fin_seller_loans WHERE status = 'bekliyor' AND created_at < %s",
        (ctx.now - timedelta(days=LOAN_PENDING_DAYS),),
    ).fetchone()
    if not row or not row[0]:
        return []
    return [Finding("alacak_onay", "finans", "uyari", f"{row[0]} girişimci alacağı onay bekliyor",
                    f"{LOAN_PENDING_DAYS} günden eski; onaylanmayan kayıt bilanço ve vergiye girmez.")]


def check_tax_settings(ctx: Ctx) -> list[Finding]:
    st = store.load_tax_settings(ctx.conn, "llc")
    total = sum((p.share for p in st.partners), ZERO)
    if abs(total - 1) <= Decimal("0.0001"):
        return []
    return [Finding("vergi_paylar", "finans", "uyari", "LLC ortak payları %100 değil",
                    f"Vergi ayarlarındaki paylar toplamı %{(total * 100).quantize(Decimal('0.1'))}.")]


def check_ingest(ctx: Ctx) -> list[Finding]:
    """Satış verisi tazeliği (yalnız mesaide) ve saatlik akışın kaçması."""
    if not is_mesai(ctx.now):
        return []
    from pusula.panel_status import load_panel_readiness

    out: list[Finding] = []
    ready = load_panel_readiness(ctx.now)
    if ready.warn and ready.due_at is not None:
        out.append(Finding("saatlik_akis", "satis", "kritik", "Saatlik veri akışı kaçtı",
                           f"{ready.due_at:%H:%M} çalışması yok; son başarılı "
                           + (f"{ready.last_at:%d.%m %H:%M}" if ready.last_at else "yok") + "."))
    for s in ready.sources:
        if s.stale:
            out.append(Finding(f"veri_eski:{s.key}", "satis", "uyari", f"{s.label} verisi eski",
                               f"Son kayıt {s.latest.astimezone(TZ):%d.%m %H:%M}" if s.latest else "Kayıt yok"))
    return out


def mentor_findings(
    *, now: datetime, last_snapshot: datetime | None, last_closed: date | None,
    moved: Sequence[tuple[str, str, int]], has_scenario: bool,
) -> list[Finding]:
    """Saf: mentor canlı verisinin tazeliği, mentordan mentor olmayana geçen mağazalar, ayın senaryosu.
    moved: (eski mentor, yeni sahip, Rexven'e bağlı mağaza sayısı)."""
    out: list[Finding] = []
    local = now.astimezone(TZ)
    t = local.time()
    # Yerel saatlik iş 09:30–19:30 her gün; ilk görüntüye ve birkaç dakikalık kaymaya pay.
    if MENTOR_LIVE_FROM <= t <= MENTOR_LIVE_UNTIL and (last_snapshot is None or now - last_snapshot > MENTOR_SNAPSHOT_STALE):
        out.append(Finding(
            "mentor_canli", "satis", "uyari", "Mentor canlı verisi gelmiyor",
            ("Son görüntü " + (f"{last_snapshot.astimezone(TZ):%d.%m %H:%M}" if last_snapshot else "yok") + ". "
             "Saatlik iş (Rexven Mentor Canli) yönetici bilgisayarında çalışır: bilgisayar kapalı ya da uykuda "
             "veya Rexven bağlantısı (NetBird) kopuk. Ekip Canlı sayfasında bugünü göremez."),
        ))
    yesterday = local.date() - timedelta(days=1)
    if t >= MENTOR_CLOSED_BY and (last_closed is None or last_closed < yesterday):
        out.append(Finding(
            "mentor_gunluk", "satis", "uyari", "Mentor kapanmış günleri eksik",
            (f"Son kapanmış gün {last_closed:%d.%m.%Y}" if last_closed else "Kapanmış gün yok")
            + f", dün ({yesterday:%d.%m}) gelmedi. Günlük iş (Rexven Mentor Primi, 09:00) yönetici bilgisayarında çalışır; "
            "prim, tahmin ve sabah özetleri eksik günle hesaplanır.",
        ))
    for old, new, n in moved:
        out.append(Finding(
            f"mentor_magaza:{old}:{new}", "satis", "uyari", f"{old} mentorunun {n} mağazası {new} üzerinde",
            f"Son {MENTOR_MOVE_DAYS} günde mentordan mentor olmayana geçti; bu mağazaların ürünü mentor primine sayılmıyor. "
            "Devir yanlışsa Zoho Stores'ta sahibi geri alınmalı (ürün o gün mağaza kimdeyse ona sayılır, geçmiş gün geri gelmez).",
        ))
    if not has_scenario:
        out.append(Finding(f"mentor_senaryo:{local:%Y-%m}", "satis", "uyari", f"{local:%m.%Y} için prim senaryosu tanımlı değil",
                           "Mentor ve iş geliştirme primi kademesiz kalır (pusula/mentor_prim.py SENARYO)."))
    return out


def check_mentor(ctx: Ctx) -> list[Finding]:
    """Mentorluk: yerel işin saatlik görüntüsü ve sabahki kapanmış günü, mentor mağazası devirleri."""
    from pusula import mentor_prim

    if not _has_table(ctx.conn, "mentor_urun_saatlik"):
        return []
    org = get_org_id()
    names = sorted(name for name, _ in mentor_prim.load_mentors(ctx.conn).values())
    snap = ctx.conn.execute("SELECT max(at) FROM mentor_urun_saatlik WHERE org_id = %s", (org,)).fetchone()[0]
    closed = ctx.conn.execute(
        "SELECT max(day) FROM mentor_urun_gunluk WHERE org_id = %s AND owner = %s", (org, mentor_prim.TOTAL)
    ).fetchone()[0]
    moved = ctx.conn.execute(
        """
        SELECT d.owner_name, s.owner_name, count(*)::int
        FROM crm_stores s JOIN crm_store_daily d ON d.org_id = s.org_id AND d.store_id = s.store_id
        WHERE s.org_id = %s AND s.rexven_id IS NOT NULL
          AND d.day = (SELECT max(day) FROM crm_store_daily WHERE org_id = %s AND day <= %s)
          AND d.owner_name = ANY(%s) AND s.owner_name IS NOT NULL AND NOT s.owner_name = ANY(%s)
        GROUP BY 1, 2 ORDER BY 1, 2
        """,
        (org, org, ctx.today - timedelta(days=MENTOR_MOVE_DAYS), names, names),
    ).fetchall() if names else []
    return mentor_findings(
        now=ctx.now, last_snapshot=snap, last_closed=closed, moved=[(r[0], r[1], r[2]) for r in moved],
        has_scenario=mentor_prim.month_key(ctx.today) in mentor_prim.SENARYO,
    )


def satican_findings(
    *, now: datetime, paused: bool, first_left: int, second_left: int, overdue: int, yesterday_calls: int,
    last_call: datetime | None, calling: bool,
) -> list[Finding]:
    """Saf: SatıCan merdiveni. Yeni kayıtlar beklemedeyken her sabah bir hatırlatma (anahtar günlük); ikinci
    arama 48 saati geçtiyse ve pencere açıkken arama durduysa uyarı."""
    out: list[Finding] = []
    local = now.astimezone(TZ)
    if paused and local.time() >= SATICAN_REMIND_AT:
        out.append(Finding(
            f"satican_yeni_beklemede:{local:%Y-%m-%d}", "satis", "uyari",
            "Hatırlatma: SatıCan yeni kayıtları aramıyor",
            f"Merdiven sürüyor: {first_left} aday ilk aramayı, {second_left} aday ikinci aramayı bekliyor; dün "
            f"{yesterday_calls} arama yapıldı. Yeni kayıtlar ekipte. Açmak için satican_arama.NEW_LEADS_PAUSED.",
        ))
    if overdue:
        out.append(Finding("satican_ikinci_gecikti", "satis", "kritik", f"SatıCan: {overdue} adayın ikinci araması 48 saati geçti",
                           "İlk aramada ulaşılamayıp 2.Arama'ya geçen aday 48 saat içinde yeniden aranmadı."))
    t = local.time()
    if (calling and (first_left or second_left) and SATICAN_IDLE_FROM <= t <= SATICAN_IDLE_UNTIL
            and (last_call is None or now - last_call > SATICAN_IDLE)):
        out.append(Finding("satican_durdu", "satis", "kritik", "SatıCan arama yapmıyor",
                           "Son arama " + (f"{last_call.astimezone(TZ):%d.%m %H:%M}" if last_call else "yok")
                           + f"; listede {first_left + second_left} aday bekliyor. Saatlik iş ya da hat çalışmıyor olabilir."))
    return out


def check_satican(ctx: Ctx) -> list[Finding]:
    """SatıCan merdiveni: bekleyen, geciken ikinci arama, duran arama, yeni kayıt hatırlatması."""
    from pusula import satican_arama as sa

    if not _has_table(ctx.conn, "satican_arama") or not _has_table(ctx.conn, "satican_sonrasi"):
        return []
    org = get_org_id()
    row = ctx.conn.execute(
        """
        SELECT count(*) FILTER (WHERE durum = 'bekliyor' AND etiket = %s),
               count(*) FILTER (WHERE durum = 'bekliyor' AND etiket = %s),
               count(*) FILTER (WHERE planlanan >= %s AND planlanan < %s),
               max(planlanan)
        FROM satican_arama WHERE org_id = %s
        """,
        (sa.FIRST_TAG, sa.SECOND_TAG, datetime.combine(ctx.today - timedelta(days=1), time(0), tzinfo=TZ),
         datetime.combine(ctx.today, time(0), tzinfo=TZ), org),
    ).fetchone()
    overdue = ctx.conn.execute(
        """
        SELECT count(*) FROM satican_arama a
        JOIN satican_sonrasi s ON s.org_id = a.org_id AND s.conversation_id = coalesce(a.conversation_id, 'kuyruk:' || a.id)
        WHERE a.org_id = %s AND a.etiket = %s AND a.durum = 'ulasilamadi' AND s.durum = %s AND a.planlanan < %s
          AND NOT EXISTS (SELECT 1 FROM satican_arama b WHERE b.org_id = a.org_id AND b.telefon = a.telefon
                          AND b.id > a.id AND b.durum <> 'bekliyor')
        """,
        (org, sa.FIRST_TAG, sa.SECOND_TAG, ctx.now - sa.SECOND_BY),
    ).fetchone()[0]
    return satican_findings(now=ctx.now, paused=sa.NEW_LEADS_PAUSED, first_left=row[0], second_left=row[1],
                            overdue=overdue, yesterday_calls=row[2], last_call=row[3], calling=sa.enabled())


CHECKS: Sequence[tuple[str, Callable[[Ctx], list[Finding]]]] = (
    ("Üretici ödemesi ↔ Rexven", check_producer_payouts),
    ("Finans uyarıları", check_finance_alerts),
    ("Bakiye ve beslemeler", check_balances),
    ("Kategorisiz hareket", check_categories),
    ("Şirketler arası transfer", check_transfers),
    ("Kur", check_fx),
    ("Girişimci alacakları", check_loans),
    ("Vergi ayarları", check_tax_settings),
    ("Satış verisi", check_ingest),
    ("Mentorluk", check_mentor),
    ("SatıCan merdiveni", check_satican),
)


def _has_table(conn: Any, name: str) -> bool:
    row = conn.execute("SELECT to_regclass(%s)", (name,)).fetchone()
    return bool(row and row[0])


def run_checks(ctx: Ctx, checks: Sequence[tuple[str, Callable[[Ctx], list[Finding]]]] = CHECKS) -> list[Finding]:
    out: list[Finding] = []
    for name, fn in checks:
        try:
            out.extend(fn(ctx))
        except Exception as exc:  # bir kontrolün hatası diğerlerini durdurmaz
            log.exception("gozcu kontrolü hata: %s", name)
            ctx.conn.rollback()
            out.append(Finding(f"kontrol_hata:{fn.__name__}", "gozcu", "uyari", f"Kontrol çalışmadı: {name}",
                               f"{type(exc).__name__}: {str(exc)[:200]}"))
    return out


# --- kayıt ve bildirim ---------------------------------------------------------------------


def record(conn: Any, findings: Sequence[Finding], now: datetime) -> dict[str, int]:
    """Bulguları yazar: yeni / yeniden açılan bildirim bekler, görülmeyen kapanır."""
    ensure_schema(conn)
    keys = {f.key for f in findings}
    opened = 0
    for f in findings:
        cur = conn.execute(
            """
            INSERT INTO gozcu_alerts (key, area, severity, title, detail, first_seen, last_seen)
            VALUES (%s, %s, %s, %s, %s, %s, %s)
            ON CONFLICT (key) DO UPDATE SET
                area = EXCLUDED.area, severity = EXCLUDED.severity, title = EXCLUDED.title,
                detail = EXCLUDED.detail, last_seen = EXCLUDED.last_seen,
                first_seen = CASE WHEN gozcu_alerts.resolved_at IS NULL THEN gozcu_alerts.first_seen ELSE EXCLUDED.first_seen END,
                notified_at = CASE WHEN gozcu_alerts.resolved_at IS NULL THEN gozcu_alerts.notified_at END,
                resolved_at = NULL
            RETURNING (xmax = 0) OR notified_at IS NULL
            """,
            (f.key, f.area, f.severity, f.title, f.detail, now, now),
        )
        opened += bool(cur.fetchone()[0])
    closed = conn.execute(
        "UPDATE gozcu_alerts SET resolved_at = %s WHERE resolved_at IS NULL AND NOT (key = ANY(%s))",
        (now, list(keys)),
    ).rowcount
    conn.execute(
        """
        INSERT INTO sync_state (org_id, source_name, last_synced_at, updated_at) VALUES (%s, %s, %s, %s)
        ON CONFLICT (org_id, source_name) DO UPDATE SET last_synced_at = EXCLUDED.last_synced_at, updated_at = EXCLUDED.updated_at
        """,
        (get_org_id(), RUN_SOURCE, now, now),
    )
    return {"open": len(keys), "pending": opened, "closed": closed}


def notice_text(rows: Sequence[dict[str, Any]], link: str) -> str:
    lines = [f"*Gözcü* · {len(rows)} yeni tutarsızlık"]
    for r in sorted(rows, key=lambda r: (SEVERITIES.index(r["severity"]), r["title"])):
        mark = "🔴" if r["severity"] == "kritik" else "🟠"
        lines.append(f"{mark} {r['title']}" + (f"\n   {r['detail']}" if r["detail"] else ""))
    lines.append(f"Ayrıntı: {link}")
    return "\n".join(lines)


def notify(conn: Any, now: datetime, send: Callable[[str, str], Any] | None = None) -> int:
    """Bildirilmemiş açık sorunları tek Cliq mesajıyla yöneticiye gönderir."""
    with conn.cursor(row_factory=dict_row) as cur:
        rows = cur.execute(
            "SELECT key, severity, title, detail FROM gozcu_alerts WHERE resolved_at IS NULL AND notified_at IS NULL"
        ).fetchall()
    if not rows:
        return 0
    if send is None:
        from pusula.block_share import post_cliq

        send = post_cliq
    from pusula.panel_auth import ADMIN_EMAIL

    send(notice_text(rows, f"{panel_url()}/#/gozcu"), os.environ.get("GOZCU_CLIQ_USERS") or ADMIN_EMAIL)
    conn.execute("UPDATE gozcu_alerts SET notified_at = %s WHERE key = ANY(%s)", (now, [r["key"] for r in rows]))
    return len(rows)


def run(conn: Any, now: datetime | None = None, send: Callable[[str, str], Any] | None = None) -> dict[str, int]:
    now = now or datetime.now(TZ)
    findings = run_checks(Ctx(conn, now))
    stats = record(conn, findings, now)
    conn.commit()
    stats["sent"] = notify(conn, now, send)
    conn.commit()
    return stats


def view(conn: Any, now: datetime) -> dict[str, Any]:
    """Panel: açık sorunlar, son 14 günde kapananlar ve son çalışma."""
    ensure_schema(conn)
    with conn.cursor(row_factory=dict_row) as cur:
        rows = cur.execute(
            """
            SELECT key, area, severity, title, detail, first_seen, last_seen, resolved_at, notified_at
            FROM gozcu_alerts WHERE resolved_at IS NULL OR resolved_at > %s
            ORDER BY resolved_at IS NOT NULL, severity, first_seen DESC
            """,
            (now - timedelta(days=14),),
        ).fetchall()
    last = conn.execute(
        "SELECT last_synced_at FROM sync_state WHERE org_id = %s AND source_name = %s", (get_org_id(), RUN_SOURCE)
    ).fetchone()
    return {
        "last_run": last[0] if last else None,
        "checks": [name for name, _ in CHECKS],
        "open": [r for r in rows if r["resolved_at"] is None],
        "resolved": [r for r in rows if r["resolved_at"] is not None],
        "thresholds": {"satis": {k: v.total_seconds() / 3600 for k, v in FRESHNESS_THRESHOLDS.items()}},
    }
