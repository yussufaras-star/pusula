"""Finans API'si (/api/finance/*).

Kapı router seviyesindedir: buraya eklenen her uç finance_user'dan geçer.
Temsilci ve PUSULA_FINANCE_EMAILS dışındaki yönetici 403 alır. Cron ucu
(/api/cron/finance-sync) oturumla değil CRON_SECRET ile korunur; ayrı
router'dadır (cron_router).
"""

from __future__ import annotations

import base64
import binascii
import logging
import os
from collections.abc import Iterable, Iterator
from contextlib import contextmanager
from datetime import date, datetime, timedelta
from decimal import Decimal
from typing import Any, Literal, TypeVar

from fastapi import APIRouter, Body, Depends, HTTPException
from fastapi.encoders import jsonable_encoder
from fastapi.responses import RedirectResponse
from psycopg import errors as pg_errors
from pydantic import BaseModel, Field, ValidationError

from pusula.db.models import (
    API_PROVIDERS,
    CompanyId,
    Currency,
    FinAccount,
    FinCategoryRule,
    FinCompany,
    FinDecision,
    FinPlannedItem,
    FinSnapshot,
    FinSnapshotLine,
    FinTaxSettings,
    FinWallet,
    Money,
    SnapshotSection,
)
from pusula.finance import alerts, analytics, clemta, compass, drive, kpi, loans, payroll, platforms, reserve, salary_month, sources, store, tr_bills, views, weekly
from pusula.finance.fx import load_fx
from pusula.finance.snapshot import (
    SECTION_BY_KEY,
    mail_summary,
    side_of,
)
from pusula.finance.sync import run_finance_sync
from pusula.finance.statement import (
    Parsed,
    Sheet,
    StatementError,
    StatementMapping,
    apply_mapping,
    card_signs,
    find_header,
    guess_mapping,
    read_rows,
)
from pusula.metrics import TZ
from pusula.panel_auth import AuthUser
from pusula.panel_data import connect
from pusula.web.auth import finance_user, require_cron

ModelT = TypeVar("ModelT", bound=BaseModel)
PREVIEW_ROWS = 8
STATEMENT_PROVIDERS = ("csv", "manual")
MANUAL_SYNC_MIN_GAP = 60


def require_database() -> None:
    if not (os.environ.get("DATABASE_URL_POOLED") or os.environ.get("DATABASE_URL")):
        raise HTTPException(
            status_code=503,
            detail="DATABASE_URL_POOLED / DATABASE_URL yapılandırılmamış",
        )


# Sıra önemli: yetki kontrolü yapılandırma hatasından önce gelir.
logger = logging.getLogger(__name__)

router = APIRouter(
    prefix="/api/finance",
    dependencies=[Depends(finance_user), Depends(require_database)],
)
cron_router = APIRouter(dependencies=[Depends(require_cron), Depends(require_database)])
# Paraşüt onay dönüşü: tarayıcı Paraşüt'ten gelir, strict oturum çerezi taşımaz; tek kullanımlık
# state (veritabanında, 15 dk) doğrular.
oauth_router = APIRouter(dependencies=[Depends(require_database)])


@router.get("/companies")
def companies() -> Any:
    with connect() as conn:
        return jsonable_encoder(store.load_companies(conn))


# --- ekstre yükleme ----------------------------------------------------------------


class StatementBody(BaseModel):
    filename: str
    content_b64: str
    # Boşsa başlıktan tahmin edilir; kullanıcı önizlemede düzeltip geri yollar.
    mapping: StatementMapping | None = None
    invert: bool = False
    update_balance: bool = True


def _statement_account(conn: Any, account_id: int) -> FinAccount:
    account = store.load_account(conn, account_id)
    if account is None:
        raise HTTPException(status_code=404, detail="Hesap bulunamadı")
    if account.provider not in STATEMENT_PROVIDERS:
        raise HTTPException(
            status_code=400, detail="Bu hesap API ile senkronize ediliyor; ekstre yüklenmez"
        )
    return account


def parse_statement(body: StatementBody) -> tuple[Sheet, StatementMapping | None, Parsed | None]:
    """Dosya → başlık, kullanılan eşleme, hareketler. Eşleme yoksa hareket yok."""
    try:
        data = base64.b64decode(body.content_b64, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise HTTPException(status_code=400, detail="Dosya içeriği okunamadı") from exc
    try:
        sheet = find_header(read_rows(body.filename, data))
    except StatementError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    mapping = body.mapping or guess_mapping(sheet.header)
    if mapping is None:
        return sheet, None, None
    width = len(sheet.header)
    for index in mapping.model_dump().values():
        if index is not None and not 0 <= index < width:
            raise HTTPException(status_code=400, detail="Sütun eşlemesi dosyayla uyuşmuyor")
    return sheet, mapping, apply_mapping(sheet, mapping, body.invert)


@router.post("/accounts/{account_id}/statement/preview")
def statement_preview(account_id: int, body: StatementBody) -> Any:
    """Yüklemeden önce: başlık, tahmini eşleme, ilk satırlar, kaçı zaten var."""
    sheet, mapping, parsed = parse_statement(body)
    with connect() as conn:
        account = _statement_account(conn, account_id)
        if parsed is not None and account.type == "card":
            parsed = card_signs(parsed)
        duplicates = 0
        if parsed is not None:
            ids = [t.external_id for t in parsed.txs]
            duplicates = len(store.existing_external_ids(conn, account_id, ids))
    span = parsed.date_range if parsed else None
    return jsonable_encoder(
        {
            "currency": account.currency,
            "header": sheet.header,
            "header_index": sheet.header_index,
            "mapping": mapping,
            "count": len(parsed.txs) if parsed else 0,
            "skipped": parsed.skipped if parsed else len(sheet.rows),
            "duplicates": duplicates,
            "date_from": span[0] if span else None,
            "date_to": span[1] if span else None,
            "last_balance": parsed.last_balance if parsed else None,
            "sample": [
                {
                    "booked_at": t.booked_at,
                    "description": t.description,
                    "amount": t.amount,
                    "balance": t.balance,
                }
                for t in (parsed.txs[:PREVIEW_ROWS] if parsed else [])
            ],
        }
    )


@router.post("/accounts/{account_id}/statement/import")
def statement_import(account_id: int, body: StatementBody) -> Any:
    _, mapping, parsed = parse_statement(body)
    if mapping is None or parsed is None:
        raise HTTPException(status_code=400, detail="Sütun eşlemesi gerekli")
    if not parsed.txs:
        raise HTTPException(status_code=400, detail="Dosyada okunabilen hareket yok")
    with connect() as conn:
        account = _statement_account(conn, account_id)
        if account.type == "card":
            parsed = card_signs(parsed)
        result = store.import_statement(
            conn,
            account,
            parsed,
            store.load_companies(conn),
            body.update_balance,
            datetime.now(TZ),
        )
        span = parsed.date_range
        if span:
            since = span[0] - timedelta(days=analytics.OWN_MATCH_DAYS)
            store.apply_own_transfers(conn, since)
            store.apply_wallet_deposits(conn, since)
            store.apply_category_rules(conn, since)
    return jsonable_encoder(
        {
            "inserted": result.inserted,
            "duplicates": result.duplicates,
            "skipped": parsed.skipped,
            "balance": result.balance,
        }
    )


# --- banka senkronu ------------------------------------------------------------------


class SyncBody(BaseModel):
    account_id: int | None = None


@router.post("/sync")
def sync_now(body: SyncBody | None = None) -> Any:
    """Paneldeki "Hesapları güncelle" butonu. Dakikada en fazla bir kez."""
    report = run_finance_sync(
        account_id=body.account_id if body else None,
        min_gap_sec=MANUAL_SYNC_MIN_GAP,
    )
    return jsonable_encoder(report)


@cron_router.get("/api/cron/finance-sync")
def finance_sync_cron() -> Any:
    """Harici tetikleyici. Vercel 60 sn sınırında kalır; kalan hesaplar sonraki çalıştırmada."""
    return jsonable_encoder(run_finance_sync())


# --- ortak yardımcılar ---------------------------------------------------------------

MAX_SPAN_DAYS = 800


def _now() -> datetime:
    return datetime.now(TZ)


def _day(raw: str | None, name: str) -> date | None:
    if not raw:
        return None
    try:
        return date.fromisoformat(raw)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=f"{name} YYYY-AA-GG olmalı") from exc


def date_range(start: str | None, end: str | None, today: date) -> tuple[date, date]:
    """Varsayılan son 6 ay; bitiş bugünü geçebilir (planlı), en fazla 800 gün."""
    first = _day(start, "Başlangıç") or views.default_start(today)
    last = _day(end, "Bitiş") or today
    if first > last:
        raise HTTPException(status_code=400, detail="Başlangıç bitişten sonra olamaz")
    if (last - first).days > MAX_SPAN_DAYS:
        raise HTTPException(status_code=400, detail="Aralık en fazla 800 gün")
    return first, last


def _scope(company: str, companies: list[FinCompany]) -> list[str]:
    try:
        return views.scope_ids(company, companies)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="Bilinmeyen şirket") from exc


def _bundle(conn: Any, since: date | None, until: date | None = None) -> views.Bundle:
    return views.Bundle(
        companies=store.load_companies(conn),
        categories=store.load_categories(conn),
        accounts=store.load_accounts(conn),
        transactions=store.load_transactions(conn, since, until) if since else [],
        planned=store.load_planned(conn),
        decisions=store.load_decisions(conn),
        fx=load_fx(conn, since),
    )


@contextmanager
def db_errors() -> Iterator[None]:
    """DB kısıt / trigger hatası → kısa Türkçe yanıt."""
    try:
        yield
    except pg_errors.RaiseException as exc:
        # Kilitli hafta trigger'ı
        message = (exc.diag.message_primary or "İşlem reddedildi") if exc.diag else "İşlem reddedildi"
        raise HTTPException(status_code=409, detail=message) from exc
    except pg_errors.UniqueViolation as exc:
        raise HTTPException(status_code=409, detail="Kayıt zaten var") from exc
    except pg_errors.ForeignKeyViolation as exc:
        raise HTTPException(status_code=400, detail="Geçersiz şirket, hesap veya kategori") from exc
    except pg_errors.CheckViolation as exc:
        raise HTTPException(status_code=400, detail="Geçersiz değer") from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


def merged(model: type[ModelT], existing: dict[str, Any] | None, changes: dict[str, Any]) -> ModelT:
    """Mevcut satır + değişiklik → tam model; kurallar (CHECK karşılıkları) burada."""
    try:
        return model(**{**(existing or {}), **changes})
    except ValidationError as exc:
        first = exc.errors()[0]
        where = ".".join(str(p) for p in first.get("loc", ()))
        text = first.get("msg", "Geçersiz değer").removeprefix("Value error, ")
        raise HTTPException(status_code=400, detail=f"{where}: {text}" if where else text) from exc


def _writable(table: str, payload: dict[str, Any]) -> dict[str, Any]:
    unknown = set(payload) - store.WRITABLE[table]
    if unknown:
        raise HTTPException(status_code=400, detail=f"Yazılamaz alan: {', '.join(sorted(unknown))}")
    return payload


def _values(record: BaseModel, keys: Iterable[str]) -> dict[str, Any]:
    data = record.model_dump()
    return {k: data[k] for k in keys}


# --- okuma ---------------------------------------------------------------------------


@router.get("/meta")
def meta() -> Any:
    with connect() as conn:
        bundle = views.Bundle(
            companies=store.load_companies(conn),
            categories=store.load_categories(conn),
            fx=load_fx(conn, _now().date()),
        )
    return jsonable_encoder(views.meta_view(bundle))


@router.get("/accounts")
def accounts(company: str = views.ALL) -> Any:
    with connect() as conn:
        bundle = views.Bundle(
            companies=store.load_companies(conn),
            accounts=store.load_accounts(conn),
            fx=load_fx(conn, _now().date()),
        )
        folders = drive.folder_status(conn)
    out = views.accounts_view(bundle, _scope(company, bundle.companies))
    by_id = {a.id: a for a in bundle.accounts}
    for row in out["accounts"]:
        row["drive"] = folders.get(row["id"])
        row["kaynak"] = sources.account_source(by_id[row["id"]], row["drive"])
    return jsonable_encoder(out)


def _with_sources(conn: Any, view: dict[str, Any]) -> dict[str, Any]:
    """Bilanço satırlarına sağ tık kaynak notu; okunamazsa bilanço notsuz döner."""
    try:
        accounts = {a.name: a for a in store.load_accounts(conn)}
        folders = drive.folder_status(conn)
    except Exception as exc:  # noqa: BLE001 — not yardımcı bilgi, bilançoyu durdurmasın
        logger.warning("kaynak notu okunamadi (%s)", type(exc).__name__)
        return view
    for card in view.get("snapshots") or []:
        for line in card.get("lines") or []:
            line["kaynak"] = sources.line_source(line, accounts, folders)
    return view


@router.get("/overview")
def overview(company: str = views.ALL, start: str | None = None) -> Any:
    now = _now()
    first, _ = date_range(start, None, now.date())
    with connect() as conn:
        # Bakiye seyri başlangıç haftasının pazartesisinden bugüne hareket ister
        bundle = _bundle(conn, analytics.week_start(first))
        bundle.wallets = store.load_wallets(conn)
        bundle.receivables = store.load_receivables(conn)
    return jsonable_encoder(views.overview_view(bundle, _scope(company, bundle.companies), first, now))


@router.get("/flows")
def flows(
    company: str = views.ALL,
    start: str | None = None,
    end: str | None = None,
    kind: str = "all",
    category: str | None = None,
    account_id: int | None = None,
    q: str | None = None,
    limit: int = views.TX_PAGE,
    offset: int = 0,
) -> Any:
    if kind not in views.TX_KINDS:
        raise HTTPException(status_code=400, detail="Geçersiz hareket türü")
    first, last = date_range(start, end, _now().date())
    with connect() as conn:
        bundle = _bundle(conn, first, last)
    return jsonable_encoder(
        views.flows_view(
            bundle,
            _scope(company, bundle.companies),
            first,
            last,
            kind=kind,
            category=category,
            account_id=account_id,
            query=q,
            limit=limit,
            offset=max(0, offset),
        )
    )


@router.get("/projection")
def projection(
    company: str = views.ALL, weeks: int = 13, weighted: bool = True, floor: float = 0
) -> Any:
    if weeks not in (13, 26):
        raise HTTPException(status_code=400, detail="Hafta sayısı 13 veya 26 olmalı")
    today = _now().date()
    with connect() as conn:
        bundle = _bundle(conn, None)
    return jsonable_encoder(
        views.projection_view(
            bundle,
            _scope(company, bundle.companies),
            today,
            weeks=weeks,
            weighted=weighted,
            floor=Decimal(str(floor)),
        )
    )


@router.get("/intercompany")
def intercompany(company: str = views.ALL, start: str | None = None, end: str | None = None) -> Any:
    first, last = date_range(start, end, _now().date())
    # Eşleşme penceresi aralığın iki ucunda da çalışsın diye kenar payı
    margin = timedelta(days=analytics.MATCH_DAYS)
    with connect() as conn:
        bundle = _bundle(conn, first - margin, last + margin)
    return jsonable_encoder(
        views.intercompany_view(bundle, _scope(company, bundle.companies), first, last)
    )


def _snapshot_data(conn: Any) -> tuple[list[FinCompany], list[FinSnapshot], list[FinSnapshotLine]]:
    companies = store.load_companies(conn)
    snapshots = store.load_snapshots(conn)
    lines = store.load_snapshot_lines(conn, [s.id for s in snapshots if s.id is not None])
    return companies, snapshots, lines


def _fixed_costs(conn: Any, scope: list[str], on: date) -> tuple[reserve.FixedCosts, dict[str, str]]:
    """Fazla nakit için önümüzdeki ayların sabit gideri (bankadan personel yıl ortalaması + biten ay)."""
    start, end = reserve.load_start(on), reserve.window(on)[1]
    # Yalnız sabit gider ve personel kategorileri okunur; cüzdan yüklemeleri gibi binlerce satır gelmesin
    txs = store.load_transactions(conn, start, end, categories=(*reserve.FIXED_CATEGORIES, *reserve.PAYROLL_CATEGORIES))
    fixed = reserve.forward_costs(txs, load_fx(conn, start), scope, on, reserve.payroll_forecast(conn, scope, on))
    names = {c.id: c.name for c in store.load_categories(conn)}
    return fixed, {**names, reserve.PAYROLL_KEY: "Personel (maaş, SGK, stopaj, yüklenici, ortak, yan hak)"}


@router.get("/snapshots")
def snapshots(company: str = views.ALL, week: str | None = None) -> Any:
    chosen = _day(week, "Hafta")
    with connect() as conn:
        companies, snaps, lines = _snapshot_data(conn)
        view = _with_sources(conn, views.snapshots_view(snaps, lines, _scope(company, companies), chosen))
    return jsonable_encoder(view)


# Bu kadar saattir senkronlanmamış API hesabı anlık bilançoda uyarı olur
LIVE_STALE_HOURS = 12


def _live_week(
    conn: Any, scope: list[str], today: date
) -> tuple[date, list[FinSnapshot], list[FinSnapshotLine]]:
    """Bu haftanın bilançosu güncel bakiyelerle kurulur, okunur ve işlem geri alınır."""
    week = today - timedelta(days=today.weekday())
    wanted = set(weekly.auto_companies(conn))
    try:
        # Bu hafta elle açılmışsa yerine anlık olanı kur (geri alınır)
        conn.execute("DELETE FROM fin_snapshots WHERE week_date = %s", (week,))
        weekly.create_week(conn, week, today, [c for c in scope if c in wanted])
        _, snaps, lines = _snapshot_data(conn)
    finally:
        conn.rollback()
    return week, snaps, lines


def _stale_accounts(accounts: list[FinAccount], scope: list[str], now: datetime) -> list[dict[str, Any]]:
    limit = now - timedelta(hours=LIVE_STALE_HOURS)
    return [
        {"name": a.name, "balance_at": a.balance_at}
        for a in accounts
        if a.active
        and a.company_id in scope
        and a.provider not in ("manual", "csv")
        and (a.balance_at is None or a.balance_at < limit)
    ]


@router.get("/snapshots/period")
def snapshot_period(company: str = views.ALL, period: str = "ay", end: str | None = None) -> Any:
    """Ay / çeyrek / yıl sonu bilançosu ve önceki dönem sonuyla kıyas. Haftalık
    bilançonun aynı yoluyla, dönem sonu bakiyeleri hareketlerden geri hesaplanarak
    kurulur ve işlem geri alınır (kaydedilmez). İçinde bulunulan dönem bugünle."""
    if period not in weekly.PERIODS:
        raise HTTPException(status_code=400, detail="Dönem ay, ceyrek ya da yil olmalı")
    now = _now()
    today = now.date()
    with connect() as conn:
        companies = store.load_companies(conn)
        scope = _scope(company, companies)
        starts = weekly.history_starts(conn)
        since = min((starts[c] for c in scope if c in starts), default=None)
        ends = weekly.period_ends(period, today, since)
        chosen = weekly.period_end(period, _day(end, "Dönem sonu") or today)
        previous = weekly.previous_end(period, chosen)
        try:
            ids = set(weekly.period_sheets(conn, scope, [previous, chosen], today))
            _, snaps, lines = _snapshot_data(conn)
            gaps = weekly.history_gaps(conn, scope, min(chosen, today))
        finally:
            conn.rollback()
    built = [s for s in snaps if s.id in ids]
    week = max((s.week_date for s in built), default=None)
    with connect() as conn:
        view = _with_sources(conn, views.snapshots_view(built, lines, scope, week))
    return jsonable_encoder(
        {
            **view,
            "period": period,
            "end": min(chosen, today),
            "ongoing": chosen > today,
            "previous_end": previous,
            "ends": ends,
            "gaps": gaps,
            "as_of": now,
        }
    )


@router.get("/snapshots/live")
def snapshot_live(company: str = views.ALL) -> Any:
    """Anlık bilanço: bu haftanın bilançosu güncel bakiyelerle kurulur, okunur ve
    işlem geri alınır (hiçbir şey kaydedilmez). Toplamlar, kurlar ve önceki
    hafta kıyası kayıtlı bilançoyla aynı yoldan hesaplanır. Kaynak yalnız Rexven,
    banka / fintech API'leri ve yüklenen ekstreler (elle tablo okunmaz)."""
    now = _now()
    with connect() as conn:
        companies = store.load_companies(conn)
        scope = _scope(company, companies)
        accounts = store.load_accounts(conn)
        week, snaps, lines = _live_week(conn, scope, now.date())
    with connect() as conn:
        view = _with_sources(conn, views.snapshots_view(snaps, lines, scope, week))
    return jsonable_encoder({**view, "live": True, "as_of": now, "stale_accounts": _stale_accounts(accounts, scope, now)})


@router.get("/reserve")
def reserve_live(company: str = views.ALL) -> Any:
    """Fazla nakit, anlık bilançodan: nakit − KV borç − 6 aylık sabit gider."""
    now = _now()
    with connect() as conn:
        companies = store.load_companies(conn)
        scope = _scope(company, companies)
        accounts = store.load_accounts(conn)
        week, snaps, lines = _live_week(conn, scope, now.date())
        fixed, names = _fixed_costs(conn, scope, now.date())
    view = views.reserve_view(snaps, lines, scope, week, fixed, names)
    return jsonable_encoder({"reserve": view, "as_of": now, "stale_accounts": _stale_accounts(accounts, scope, now)})


@router.get("/snapshots/summary")
def snapshot_summary(week: str, company: str = views.ALL) -> Any:
    chosen = _day(week, "Hafta")
    with connect() as conn:
        companies, snaps, lines = _snapshot_data(conn)
        decisions = store.load_decisions(conn)
    scope = _scope(company, companies)
    by_snapshot: dict[int, list[FinSnapshotLine]] = {}
    for line in lines:
        by_snapshot.setdefault(line.snapshot_id, []).append(line)
    text = mail_summary(
        chosen,
        [c for c in companies if c.id in scope],
        [s for s in snaps if s.company_id in scope],
        by_snapshot,
        [d for d in decisions if d.company_id is None or d.company_id in scope],
    )
    return {"text": text}


@router.get("/recurring")
def recurring_payments(company: str = views.ALL, start: str | None = None, end: str | None = None) -> Any:
    first, last = date_range(start, end, _now().date())
    with connect() as conn:
        bundle = _bundle(conn, first, last)
    return jsonable_encoder(views.recurring_view(bundle, _scope(company, bundle.companies), first, last))


@router.get("/tax")
def tax_screen(company: str = "llc", start: str | None = None, end: str | None = None) -> Any:
    """Cüzdanlar + kalan net varlık + vergi senaryoları (tek şirket)."""
    now = _now()
    first, last = date_range(start, end, now.date())
    with connect() as conn:
        companies = store.load_companies(conn)
        if company not in {c.id for c in companies}:
            raise HTTPException(status_code=400, detail="Vergi ekranı tek şirket için")
        # Ödenen vergi yıl başından; yüklemeler seçili aralıktan
        bundle = _bundle(conn, min(first, date(now.year, 1, 1)), max(last, now.date()))
        wallets = store.load_wallets(conn)
        settings = store.load_tax_settings(conn, company)
        loan_entries = loans.load_entries(conn)
        book = clemta.load_book(conn)
    return jsonable_encoder(views.tax_view(bundle, wallets, settings, company, first, last, now, loan_entries, book))


@router.get("/decisions")
def decisions(company: str = views.ALL) -> Any:
    with connect() as conn:
        companies = store.load_companies(conn)
        rows = store.load_decisions(conn)
    return jsonable_encoder(views.decisions_view(rows, _scope(company, companies), _now().date()))


# --- yazma: hareket ------------------------------------------------------------------


class TxPatch(BaseModel):
    category_id: str | None = None
    counterparty_company_id: CompanyId | None = None
    # Kategori seçilince aynı karşı taraf için kural oluştur ve benzerlerine uygula
    learn: bool = True


# Kural öğrenilmeyen kategoriler: şirketler arası karşı şirketle işaretlenir.
NO_LEARN = frozenset({analytics.IC_CATEGORY})


def _category_kinds(conn: Any) -> dict[str, str]:
    return analytics.category_kinds(store.load_categories(conn))


@router.patch("/transactions/{tx_id}")
def patch_transaction(tx_id: int, body: TxPatch) -> Any:
    """Kategori / şirketler arası düzeltmesi. Senkron bu satırı bir daha değiştirmez.

    learn: seçilen kategori aynı karşı taraf (ve yön) için kullanıcı kuralı
    olur; o karşı tarafın diğer kategorisiz hareketleri de hemen kategorilenir.
    """
    changes = body.model_dump(include=body.model_fields_set - {"learn"})
    similar = 0
    with connect() as conn, db_errors():
        tx = store.load_transaction(conn, tx_id)
        if tx is None:
            raise HTTPException(status_code=404, detail="Hareket bulunamadı")
        if changes.get("counterparty_company_id") == tx.company_id:
            raise HTTPException(status_code=400, detail="Karşı şirket hareketin kendi şirketi olamaz")
        if "category_id" not in changes and "counterparty_company_id" in changes:
            # Şirketler arası işareti kategoriyi de taşır
            if changes["counterparty_company_id"]:
                changes["category_id"] = analytics.IC_CATEGORY
            elif tx.category_id == analytics.IC_CATEGORY:
                changes["category_id"] = None
        changes["user_edited_at"] = _now()
        changes["category_rule_id"] = None
        store.update_row(conn, "fin_transactions", tx_id, changes)

        category = changes.get("category_id")
        key = analytics.tx_rule_key(tx)
        if body.learn and "category_id" in body.model_fields_set and category and category not in NO_LEARN and len(key) >= 2:
            direction = "in" if tx.amount > 0 else "out"
            store.upsert_rule(
                conn,
                FinCategoryRule(
                    company_id=tx.company_id,
                    direction=direction,
                    match_type="exact",
                    pattern=key,
                    category_id=category,
                    source="user",
                    label=(tx.counterparty or tx.description).strip()[:120],
                ),
            )
            similar = store.apply_category_rules(conn)
        updated = store.load_transaction(conn, tx_id)
    return jsonable_encoder({**(updated.model_dump() if updated else {}), "similar": similar})


# --- kategori kuralları -----------------------------------------------------------------


class RuleBody(BaseModel):
    pattern: str
    match_type: Literal["exact", "contains"] = "contains"
    direction: Literal["in", "out", "any"] = "any"
    company_id: CompanyId | None = None
    category_id: str
    label: str | None = None  # gösterilecek özgün yazım (boşsa kalıp)


@router.get("/rules")
def rules() -> Any:
    with connect() as conn:
        items = store.load_rules(conn)
        usage = dict(
            conn.execute(
                "SELECT category_rule_id, count(*) FROM fin_transactions"
                " WHERE category_rule_id IS NOT NULL GROUP BY 1"
            ).fetchall()
        )
    return jsonable_encoder(
        {"rules": [{**r.model_dump(), "matched": int(usage.get(r.id, 0))} for r in items]}
    )


@router.post("/rules")
def create_rule(body: RuleBody) -> Any:
    """Kullanıcı kuralı; kayıtlı kategorisiz hareketlere hemen uygulanır."""
    pattern = analytics.rule_key(body.pattern)
    if len(pattern) < 2:
        raise HTTPException(status_code=400, detail="Kalıp en az 2 karakter olmalı")
    with connect() as conn, db_errors():
        if body.category_id not in _category_kinds(conn):
            raise HTTPException(status_code=400, detail="Bilinmeyen kategori")
        if body.category_id in NO_LEARN:
            raise HTTPException(status_code=400, detail="Şirketler arası, karşı şirket seçilerek işaretlenir")
        rule_id = store.upsert_rule(
            conn,
            FinCategoryRule(
                company_id=body.company_id,
                direction=body.direction,
                match_type=body.match_type,
                pattern=pattern + (" " if body.pattern.endswith(" ") and body.match_type == "contains" else ""),
                category_id=body.category_id,
                source="user",
                label=(body.label or body.pattern).strip()[:120],
            ),
        )
        applied = store.apply_category_rules(conn)
    return {"id": rule_id, "applied": applied}


@router.delete("/rules/{rule_id}")
def remove_rule(rule_id: int) -> Any:
    """Kuralı siler, verdiği kategorileri geri alır; kalanlara diğer kurallar uygulanır."""
    with connect() as conn, db_errors():
        reverted = store.delete_rule(conn, rule_id)
        if reverted is None:
            raise HTTPException(status_code=404, detail="Kural bulunamadı")
        reapplied = store.apply_category_rules(conn)
    return {"id": rule_id, "reverted": reverted, "reapplied": reapplied}


@router.get("/uncategorized")
def uncategorized(
    company: str = views.ALL, start: str | None = None, end: str | None = None, limit: int = 20
) -> Any:
    """Kategorisiz karşı taraflar, USD hacmine göre; seçili dönemle (kategori kırılımıyla aynı).

    total: dönemdeki tüm kategorisiz hareketler (elle kategorisiz bırakılanlar
    dahil), kırılımdaki "Kategorisiz" sayısıyla aynı. Liste yalnız kural adayları.
    """
    first, last = date_range(start, end, _now().date())
    with connect() as conn:
        companies = store.load_companies(conn)
        scope = _scope(company, companies)
        txs = [t for t in store.load_uncategorized(conn, first) if t.booked_at <= last and t.company_id in scope]
        names = {a.id: a.name for a in store.load_accounts(conn)}
        table = load_fx(conn, first)
        total = conn.execute(
            "SELECT count(*) FROM fin_transactions WHERE category_id IS NULL"
            " AND counterparty_company_id IS NULL AND booked_at BETWEEN %s AND %s"
            " AND company_id = ANY(%s)",
            (first, last, list(scope)),
        ).fetchone()[0]
    rows = analytics.top_uncategorized(txs, table, max(1, min(limit, 100)))
    for row in rows:
        for t in row["txs"]:  # type: ignore[attr-defined]
            t["account"] = names.get(t.pop("account_id"), "")
    return jsonable_encoder({"items": rows, "total": int(total), "missing_fx": sorted(table.missing)})


# --- yazma: hesap --------------------------------------------------------------------


def _statement_card(account: FinAccount) -> bool:
    """Ekstreyle beslenen kart: borcu elle yazılmaz, ekstreden hesaplanır."""
    return account.type == "card" and account.provider == "csv"


def _manual_balance(account: FinAccount, values: dict[str, Any]) -> None:
    if _statement_card(account):
        if values.pop("current_balance") != 0:
            raise HTTPException(status_code=400, detail="Kart borcu elle girilmez, ekstreden hesaplanır")
        return
    values["balance_at"] = _now()


@router.post("/accounts")
def create_account(payload: dict[str, Any] = Body(...)) -> Any:
    _writable("fin_accounts", payload)
    account = merged(FinAccount, None, payload)
    values = _values(account, payload)
    if "current_balance" in values:
        _manual_balance(account, values)
    with connect() as conn, db_errors():
        new_id = store.insert_row(conn, "fin_accounts", values)
    return {"id": new_id}


@router.patch("/accounts/{account_id}")
def patch_account(account_id: int, payload: dict[str, Any] = Body(...)) -> Any:
    _writable("fin_accounts", payload)
    with connect() as conn, db_errors():
        existing = store.load_row(conn, "fin_accounts", account_id)
        if existing is None:
            raise HTTPException(status_code=404, detail="Hesap bulunamadı")
        account = merged(FinAccount, existing, payload)
        values = _values(account, payload)
        if "current_balance" in values:
            if account.provider in API_PROVIDERS:
                raise HTTPException(status_code=400, detail="API hesabının bakiyesi senkronla güncellenir")
            _manual_balance(account, values)
        store.update_row(conn, "fin_accounts", account_id, values)
    return {"id": account_id}


# --- yazma: planlı kalem ve karar ----------------------------------------------------


def _create(table: str, model: type[BaseModel], payload: dict[str, Any]) -> dict[str, int]:
    _writable(table, payload)
    record = merged(model, None, payload)
    with connect() as conn, db_errors():
        return {"id": store.insert_row(conn, table, _values(record, payload))}


def _patch(table: str, model: type[BaseModel], row_id: int, payload: dict[str, Any]) -> dict[str, int]:
    _writable(table, payload)
    with connect() as conn, db_errors():
        existing = store.load_row(conn, table, row_id)
        if existing is None:
            raise HTTPException(status_code=404, detail="Kayıt bulunamadı")
        record = merged(model, existing, payload)
        store.update_row(conn, table, row_id, _values(record, payload))
    return {"id": row_id}


def _delete(table: str, row_id: int) -> dict[str, int]:
    with connect() as conn, db_errors():
        if not store.delete_row(conn, table, row_id):
            raise HTTPException(status_code=404, detail="Kayıt bulunamadı")
    return {"id": row_id}


@router.post("/planned")
def create_planned(payload: dict[str, Any] = Body(...)) -> Any:
    return _create("fin_planned_items", FinPlannedItem, payload)


@router.patch("/planned/{item_id}")
def patch_planned(item_id: int, payload: dict[str, Any] = Body(...)) -> Any:
    return _patch("fin_planned_items", FinPlannedItem, item_id, payload)


@router.delete("/planned/{item_id}")
def delete_planned(item_id: int) -> Any:
    return _delete("fin_planned_items", item_id)


@router.post("/decisions")
def create_decision(payload: dict[str, Any] = Body(...)) -> Any:
    return _create("fin_decisions", FinDecision, payload)


@router.patch("/decisions/{decision_id}")
def patch_decision(decision_id: int, payload: dict[str, Any] = Body(...)) -> Any:
    return _patch("fin_decisions", FinDecision, decision_id, payload)


@router.delete("/decisions/{decision_id}")
def delete_decision(decision_id: int) -> Any:
    return _delete("fin_decisions", decision_id)


# --- personel maliyeti -----------------------------------------------------------------


@router.get("/payroll")
def payroll_screen(company: str = views.ALL, on: date | None = None) -> Any:
    """Ödeme kayıtları: `on` günü (varsayılan bugün) geçerli satırlar; sonraki dönem değişikliğinin günü."""
    today = _now().date()
    day = on or today
    with connect() as conn:
        payroll.ensure_schema(conn)
        companies = store.load_companies(conn)
        every = payroll.load_payroll(conn)
        fx = load_fx(conn, today)
    lines = [line for line in every if payroll.valid_on(line, day)]
    view = payroll.payroll_view(lines, fx, _scope(company, companies))
    latest = fx.latest_date()
    upcoming = sorted({line.valid_from for line in every if line.active and line.valid_from and line.valid_from > today})
    return jsonable_encoder(
        {
            **view,
            "on": day,
            "today": today,
            "next_change": upcoming[0] if upcoming else None,
            "fx_date": latest,
            "fx": {k: float(v) for k, v in fx.latest_rates().items()},
            "missing_fx": sorted(fx.missing),
        }
    )


@router.get("/compass")
def compass_screen(company: str = views.ALL) -> Any:
    with connect() as conn:
        payroll.ensure_schema(conn)
        compass.ensure_schema(conn)
        companies = store.load_companies(conn)
        # Zam çalışması plan yılından önceki (2026) maaşlar üzerine kurulu.
        lines = payroll.load_payroll(conn, date(compass.PLAN_YEAR - 1, 12, 31))
        history = compass.load_history(conn)
        plan = compass.load_plan(conn)
        approval = compass.load_approval(conn)
        fx = load_fx(conn, compass.FX_SINCE)
        kpis = kpi.kpi_view(conn, lines, history, _now().date())
    view = compass.compass_view(lines, history, plan, fx, _scope(company, companies), _now().date())
    return jsonable_encoder(
        {**view, "kpi": kpis, "approval": approval, "fx_date": fx.latest_date(), "missing_fx": sorted(fx.missing)}
    )


@router.get("/compass/month")
def compass_month(month: str | None = None) -> Any:
    """Ayın ödeme tablosu: yılın kesin maaşları + o ayın satış ve mentor primi."""
    now = _now()
    try:
        chosen = date.fromisoformat(month).replace(day=1) if month else now.date().replace(day=1)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="Ay YYYY-AA-GG biçiminde olmalı") from exc
    with connect() as conn:
        fx = load_fx(conn, now.date().replace(day=1))
        view = salary_month.load_month(conn, chosen, now, fx)
    return jsonable_encoder({**view, "fx_date": fx.latest_date(), "missing_fx": sorted(fx.missing)})


@router.post("/compass/plan/approve")
def approve_compass_plan(user: AuthUser = Depends(finance_user)) -> Any:
    """Plan yılının zamlarını onaylar: fazla nakit yedeği o yılın aylarını onaylı maliyetle hesaplar."""
    with connect() as conn, db_errors():
        compass.ensure_schema(conn)
        compass.set_approval(conn, user.full_name or user.email)
    return {"ok": True}


@router.delete("/compass/plan/approve")
def unapprove_compass_plan() -> Any:
    with connect() as conn, db_errors():
        compass.ensure_schema(conn)
        compass.set_approval(conn, None)
    return {"ok": True}


@router.put("/compass/plan")
def save_compass_plan(body: compass.CompPlan) -> Any:
    with connect() as conn, db_errors():
        compass.ensure_schema(conn)
        compass.save_plan(conn, body)
    return {"ok": True}


def _payroll_ready() -> None:
    with connect() as conn:
        payroll.ensure_schema(conn)


@router.post("/payroll")
def create_payroll(payload: dict[str, Any] = Body(...)) -> Any:
    _payroll_ready()
    return _create("fin_payroll", payroll.FinPayroll, payload)


@router.patch("/payroll/{line_id}")
def patch_payroll(line_id: int, payload: dict[str, Any] = Body(...)) -> Any:
    _payroll_ready()
    return _patch("fin_payroll", payroll.FinPayroll, line_id, payload)


@router.delete("/payroll/{line_id}")
def delete_payroll(line_id: int) -> Any:
    _payroll_ready()
    return _delete("fin_payroll", line_id)


# --- yazma: cüzdan ve vergi senaryosu -------------------------------------------------


def _wallet_stamp(payload: dict[str, Any]) -> dict[str, Any]:
    """Bakiye girilip tarih verilmediyse bakiye bugün itibarıyladır."""
    if "balance" in payload and not payload.get("as_of"):
        return {**payload, "as_of": _now().date().isoformat()}
    return payload


@router.post("/wallets")
def create_wallet(payload: dict[str, Any] = Body(...)) -> Any:
    return _create("fin_wallets", FinWallet, {"as_of": _now().date().isoformat(), **_wallet_stamp(payload)})


def _manual_wallet(wallet_id: int) -> None:
    """Rexven'den gelen günlük toplam elle değiştirilmez; ertesi senkron ezerdi."""
    with connect() as conn:
        row = store.load_row(conn, "fin_wallets", wallet_id)
    if row is not None and row.get("source") == "rexven":
        raise HTTPException(status_code=400, detail="Rexven'den otomatik gelen cüzdan elle değiştirilemez")


@router.patch("/wallets/{wallet_id}")
def patch_wallet(wallet_id: int, payload: dict[str, Any] = Body(...)) -> Any:
    _manual_wallet(wallet_id)
    return _patch("fin_wallets", FinWallet, wallet_id, _wallet_stamp(payload))


@router.delete("/wallets/{wallet_id}")
def delete_wallet(wallet_id: int) -> Any:
    _manual_wallet(wallet_id)
    return _delete("fin_wallets", wallet_id)


@router.put("/tax-settings/{company_id}")
def put_tax_settings(company_id: CompanyId, payload: dict[str, Any] = Body(...)) -> Any:
    """Vergi ayarının tamamı (yıl başı net varlık, yapı, ortaklar)."""
    if "company_id" in payload or "updated_at" in payload:
        raise HTTPException(status_code=400, detail="Yazılamaz alan")
    settings = merged(FinTaxSettings, None, {**payload, "company_id": company_id})
    with connect() as conn, db_errors():
        store.save_tax_settings(conn, settings)
    return {"company_id": company_id}


# --- yazma: haftalık bilanço ---------------------------------------------------------


class NewWeekBody(BaseModel):
    week_date: date
    company_ids: list[CompanyId] | None = None  # boşsa tüm şirketler
    copy_previous: bool = True
    # Hareketlerdeki şirketler arası net transferi alacak / borç olarak ekle
    include_intercompany: bool = False


@router.post("/snapshots")
def create_week(body: NewWeekBody) -> Any:
    """Yeni hafta (ayrıntı: weekly.create_week)."""
    with connect() as conn, db_errors():
        try:
            created = weekly.create_week(
                conn,
                body.week_date,
                _now().date(),
                body.company_ids,
                copy_previous=body.copy_previous,
                include_intercompany=body.include_intercompany,
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except weekly.WeekExists as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
    return {"ids": created, "week_date": body.week_date}


class SnapshotPatch(BaseModel):
    notes: str


@router.patch("/snapshots/{snapshot_id}")
def patch_snapshot(snapshot_id: int, body: SnapshotPatch) -> Any:
    with connect() as conn, db_errors():
        if not store.update_row(conn, "fin_snapshots", snapshot_id, {"notes": body.notes}):
            raise HTTPException(status_code=404, detail="Bilanço bulunamadı")
    return {"id": snapshot_id}


@router.post("/snapshots/{snapshot_id}/lock")
def lock_snapshot(snapshot_id: int) -> Any:
    """Kesinleştir. Sonrası trigger ile değiştirilemez, kilidi açılamaz."""
    with connect() as conn, db_errors():
        if not store.update_row(conn, "fin_snapshots", snapshot_id, {"locked": True}):
            raise HTTPException(status_code=404, detail="Bilanço bulunamadı")
    return {"id": snapshot_id, "locked": True}


@router.delete("/snapshots/{snapshot_id}")
def delete_snapshot(snapshot_id: int) -> Any:
    return _delete("fin_snapshots", snapshot_id)


def _line_fx_check(snapshot: FinSnapshot, currency: str) -> None:
    if currency != "USD" and currency not in snapshot.fx:
        raise HTTPException(status_code=400, detail=f"{currency} kuru bu haftaya kilitlenmemiş")


class LineBody(BaseModel):
    section: SnapshotSection
    group_name: str
    label: str
    amount: Money
    currency: Currency
    sort: int = 0


@router.post("/snapshots/{snapshot_id}/lines")
def add_line(snapshot_id: int, body: LineBody) -> Any:
    """Elle satır; taraf bölümden gelir (özkaynak pasif tarafındadır)."""
    if not body.group_name.strip() or not body.label.strip():
        raise HTTPException(status_code=400, detail="Grup ve kalem adı gerekli")
    with connect() as conn, db_errors():
        snapshot = store.load_snapshot(conn, snapshot_id)
        if snapshot is None:
            raise HTTPException(status_code=404, detail="Bilanço bulunamadı")
        _line_fx_check(snapshot, body.currency)
        values = {**body.model_dump(), "side": side_of(body.section), "origin": "manual"}
        line_id = store.insert_line(conn, snapshot_id, values)
    return {"id": line_id}


@router.patch("/snapshot-lines/{line_id}")
def patch_line(line_id: int, payload: dict[str, Any] = Body(...)) -> Any:
    _writable("fin_snapshot_lines", payload)
    with connect() as conn, db_errors():
        line = store.load_line(conn, line_id)
        if line is None:
            raise HTTPException(status_code=404, detail="Satır bulunamadı")
        # Bölüm değişirse taraf da ona uyar (özkaynak pasiftir)
        if payload.get("section") in SECTION_BY_KEY and "side" not in payload:
            payload = {**payload, "side": side_of(payload["section"])}
        record = merged(FinSnapshotLine, line.model_dump(), payload)
        snapshot = store.load_snapshot(conn, line.snapshot_id)
        if snapshot is not None:
            _line_fx_check(snapshot, record.currency)
        store.update_row(conn, "fin_snapshot_lines", line_id, _values(record, payload))
        if set(payload) - {"sort"}:
            # Elle düzeltilen otomatik satır, hafta yeniden kurulunca korunur
            conn.execute("UPDATE fin_snapshot_lines SET origin = 'manual' WHERE id = %s AND origin <> 'manual'", (line_id,))
    return {"id": line_id}


class LineClose(BaseModel):
    company_id: str
    label: str = Field(min_length=1, max_length=300)
    day: date | None = None


@router.post("/snapshot-lines/close")
def close_line(body: LineClose, user: AuthUser = Depends(finance_user)) -> Any:
    """Elle satır kapandı (alacak tahsil edildi, borç ödendi): o günden sonra biten haftalara ve anlık
    bilançoya taşınmaz; day boşsa kapanış geri alınır. Biten haftanın bilançosu yeniden kurulur."""
    with connect() as conn, db_errors():
        weekly.close_manual(conn, body.company_id, body.label, body.day, user.full_name or user.email)
        weekly.refresh_closed_week(conn, _now().date())
    return {"ok": True}


@router.delete("/snapshot-lines/{line_id}")
def delete_line(line_id: int) -> Any:
    return _delete("fin_snapshot_lines", line_id)


# --- uyarılar ----------------------------------------------------------------------------


@router.get("/alerts")
def alert_list(company: str = views.ALL) -> Any:
    with connect() as conn:
        companies = store.load_companies(conn)
        scope = _scope(company, companies)
        now = _now()
        rows = alerts.list_alerts(conn, now, scope)
        waiting, scanned_until = alerts.waiting_producer(conn, now.date(), scope)
        checked_at = store.last_sync_run(conn)
    return jsonable_encoder(
        {
            "alerts": rows,
            "remind_days": alerts.REMIND_DAYS,
            "checked_at": checked_at,
            "rexven_scanned_until": scanned_until,
            "waiting": waiting,
        }
    )


class AlertDecision(BaseModel):
    action: Literal["guven", "riskli"]
    remind_days: int | None = None


@router.patch("/alerts/{alert_id}")
def decide_alert(alert_id: int, body: AlertDecision) -> Any:
    if body.action == "riskli" and body.remind_days not in alerts.REMIND_DAYS:
        raise HTTPException(status_code=422, detail="Hatırlatma aralığı seçin")
    with connect() as conn:
        if not alerts.decide(conn, alert_id, body.action, body.remind_days, _now()):
            raise HTTPException(status_code=404, detail="Uyarı bulunamadı")
    return {"id": alert_id}


# Dolar platformları LLC'nin (cüzdana LLC hesaplarından para girer), Trendyol AŞ'nin
PLATFORM_COMPANY = {"llc": ("etsy", "amazon", "manuel", "diger"), "tr": ("trendyol",), "gmbh": ()}


@router.get("/platforms")
def platform_screen(company: str = views.ALL, start: str | None = None, end: str | None = None) -> Any:
    """Platform kârlılığı: Rexven cüzdanlarından ürün ve kargo marjı, aylık."""
    today = _now().date()
    first, last = date_range(start, end, today)
    if company == views.ALL:
        plats: tuple[str, ...] = platforms.PLATFORMS
    elif company in PLATFORM_COMPANY:
        plats = PLATFORM_COMPANY[company]
    else:
        raise HTTPException(status_code=400, detail="Bilinmeyen şirket")
    with connect() as conn:
        fx = load_fx(conn, first)
        data = platforms.screen(conn, fx, first, last, plats, today)
    return jsonable_encoder(data)


class KargoManualBody(BaseModel):
    carrier: str = Field(min_length=1, max_length=80)
    kind: Literal["odeme", "bakiye"]
    day: date
    amount: Decimal
    currency: str = Field(pattern=r"^[A-Z]{3}$")
    note: str = Field(default="", max_length=300)


@router.post("/platforms/kargo-manual")
def add_kargo_manual(body: KargoManualBody) -> Any:
    """Elle kargo kaydı: Pusula'ya bağlı olmayan ödeme (ör. FedEx, Kuveyt kartı) ya da
    firmanın panelindeki güncel bakiye (Rexven 'Kargo Wallet Bakiyeleri', Parknes tablosu)."""
    with connect() as conn:
        entry_id = platforms.add_manual(conn, body.carrier.strip(), body.kind, body.day, body.amount, body.currency, body.note.strip())
    return {"id": entry_id}


@router.delete("/platforms/kargo-manual/{entry_id}")
def delete_kargo_manual(entry_id: int) -> Any:
    with connect() as conn:
        if not platforms.delete_manual(conn, entry_id):
            raise HTTPException(status_code=404, detail="Kayıt bulunamadı")
    return {"id": entry_id}


class LoanBody(BaseModel):
    company_id: str = Field(default="llc", min_length=1, max_length=20)
    name: str = Field(min_length=1, max_length=120)
    seller_id: int | None = Field(default=None, gt=0)
    kind: Literal["verilen", "odeme"]
    amount: Decimal = Field(gt=0)
    currency: str = Field(default="USD", pattern=r"^[A-Z]{3}$")
    day: date
    note: str = Field(default="", max_length=300)


@router.get("/loans")
def seller_loans(company: str = views.ALL) -> Any:
    """Girişimci alacakları: Rexven cüzdanına borç olarak yüklenen bakiye ve elle girilen
    panel dışı borçlar; girişimci başına açık tutar (onaylılar) ve onay bekleyenler."""
    today = _now().date()
    with connect() as conn:
        scope = _scope(company, store.load_companies(conn))
        data = loans.summary(conn, scope, load_fx(conn, today - timedelta(days=7)), today)
    return jsonable_encoder(data)


@router.post("/loans")
def add_seller_loan(body: LoanBody, user: AuthUser = Depends(finance_user)) -> Any:
    """Elle borç ya da ödeme (panel dışı borç, cüzdan dışında yapılan geri ödeme); girenin onayıyla gelir."""
    with connect() as conn:
        if body.company_id not in {c.id for c in store.load_companies(conn)}:
            raise HTTPException(status_code=400, detail="Bilinmeyen şirket")
        loan_id = loans.add_manual(
            conn, {**body.model_dump(), "name": body.name.strip(), "note": body.note.strip(), "by": user.full_name or user.email}
        )
    return {"id": loan_id}


class LoanDecision(BaseModel):
    ids: list[int] = Field(min_length=1, max_length=1000)
    status: Literal["onayli", "red", "bekliyor"]


@router.post("/loans/decide")
def decide_seller_loans(body: LoanDecision, user: AuthUser = Depends(finance_user)) -> Any:
    """Rexven'den gelen borç / düşüm kayıtlarını onayla (bilanço ve vergiye girer), reddet
    (borç değil) ya da kararı geri al."""
    with connect() as conn:
        changed = loans.decide(conn, body.ids, body.status, user.full_name or user.email)
        # Kapanmış hafta bilançosu da yeni karara göre kurulur (canlı bilanço zaten anlık)
        weekly.refresh_closed_week(conn, _now().date())
    return {"changed": changed}


@router.delete("/loans/{loan_id}")
def delete_seller_loan(loan_id: int) -> Any:
    with connect() as conn:
        if not loans.delete_manual(conn, loan_id):
            raise HTTPException(status_code=404, detail="Elle girilmiş kayıt bulunamadı (Rexven kaydı cüzdandan düzeltilir)")
    return {"id": loan_id}


@router.get("/platforms/kargo-checks")
def kargo_checks(start: str | None = None, end: str | None = None, seed: str = "") -> Any:
    """Kargo firması başına rastgele sipariş örnekleri ve son haftanın fiyat uyarıları."""
    today = _now().date()
    first, last = date_range(start, end, today)
    with connect() as conn:
        samples = platforms.spot_checks(conn, first, last, seed or today.isoformat())
        weeks = platforms.spot_weeks(conn, first, last, seed or today.isoformat())
        missing = platforms.spot_missing(conn, first, last)
        alerts = platforms.kargo_alerts(conn)
    return jsonable_encoder({"samples": samples, "weeks": weeks, "dokum_yok": missing, **alerts})


@router.get("/platforms/product-checks")
def producer_checks(start: str | None = None, end: str | None = None, seed: str = "") -> Any:
    """Ürün tarafı bağımsız kontrol: üretici para dengesi (banka ↔ Rexven) ve rastgele banka ödemesi ↔ Rexven çekimi."""
    today = _now().date()
    first, last = date_range(start, end, today)
    with connect() as conn:
        balance = platforms.producer_balance(conn, first, last)
        samples = platforms.producer_samples(conn, first, last, seed or today.isoformat())
    return jsonable_encoder({"denge": balance, "odemeler": samples})


# Finans kartları ekip koordinasyonu için yalnız bu kanala gider (başka kanal seçilemez)
FINANCE_CHANNEL = "headquarters"


class FinanceShareBody(BaseModel):
    kart: str = Field(min_length=1, max_length=60)
    baslik: str = Field(min_length=1, max_length=160)
    png: str  # base64
    # Mesaja eklenecek panel yolu (ör. "#/finans/gelir?ay=2026-12"); kartın ayrıntısı panelde açılır
    link: str | None = Field(default=None, max_length=200, pattern=r"^#/finans/[a-z0-9/?=&_-]*$")


@router.post("/share-card")
def finance_share_card(body: FinanceShareBody) -> dict[str, Any]:
    """Finans panelindeki kartın görselini #headquarters kanalına gönderir. Buton = onay."""
    from pusula.card_share import post_channel_image, validate_png

    try:
        data = base64.b64decode(body.png.split(",", 1)[-1], validate=True)
        validate_png(data)
    except (binascii.Error, ValueError) as exc:
        raise HTTPException(status_code=400, detail=f"Görsel geçersiz: {exc}") from exc
    slug = "".join(c for c in body.kart.lower() if c.isalnum() or c == "-")[:40] or "kart"
    try:
        from pusula.config import panel_url

        text = f"{body.baslik} · {_now():%d.%m %H:%M}"
        if body.link:
            text += f"\nAyrıntı: {panel_url()}/{body.link}"
        ids = post_channel_image(data, f"finans-{slug}.png", text, channel=FINANCE_CHANNEL)
    except Exception as exc:  # noqa: BLE001 — Cliq hatası kullanıcıya dönsün
        raise HTTPException(status_code=502, detail=f"Cliq'e gönderilemedi: {exc}") from exc
    return {"ok": True, "channel": FINANCE_CHANNEL, "message_ids": ids}


MONTHLY_MAX_MONTHS = 24


@router.get("/monthly")
def monthly_result(month: str | None = None, start: str | None = None, end: str | None = None) -> Any:
    """Gelir tablosu: net hasılat, faaliyet giderleri (tahakkuk), FAVÖK, amortisman, vergi, net kâr.
    month: tek ay; start + end: aylar dahil dönem (ör. çeyrek, yıl başından beri). Hepsi YYYY-AA."""
    from pusula.finance import monthly

    today = _now().date()
    current = today.replace(day=1)
    try:
        first = date.fromisoformat(f"{start or month}-01") if (start or month) else current
        last = date.fromisoformat(f"{end}-01") if end else (first if start or month else current)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="Ay YYYY-AA olmalı") from exc
    last = min(last, current)
    if first > last:
        raise HTTPException(status_code=400, detail="Başlangıç ayı bitişten sonra olamaz")
    if len(monthly.months_between(first, last)) > MONTHLY_MAX_MONTHS:
        raise HTTPException(status_code=400, detail=f"Dönem en fazla {MONTHLY_MAX_MONTHS} ay olabilir")
    with connect() as conn:
        result = monthly.period_result(conn, load_fx(conn, first), first, last, today)
    return jsonable_encoder({**result, "aylar": monthly.months_list(today, MONTHLY_MAX_MONTHS)})

# --- TR gider faturaları: Paraşüt + QNB e-Fatura -------------------------------------------


@router.get("/tr-bills/status")
def tr_bills_status() -> Any:
    """Kaynakların durumu: ayarlı mı, bağlı mı, kaç fatura, son senkron."""
    from pusula.finance.providers import parasut, qnb

    with connect() as conn:
        conn.execute(tr_bills.SCHEMA_SQL)
        rows = conn.execute(
            "SELECT source, count(*), max(synced_at), min(issue_date), max(issue_date) FROM fin_tr_bills GROUP BY source"
        ).fetchall()
        linked = parasut.configured() and parasut.connected(conn)
    stats = {r[0]: {"faturalar": r[1], "son_senkron": r[2], "ilk": r[3], "son": r[4]} for r in rows}
    return jsonable_encoder({
        "parasut": {"ayarli": parasut.configured(), "bagli": linked, **stats.get("parasut", {})},
        "qnb": {"ayarli": qnb.configured(), "bagli": qnb.configured(), **stats.get("qnb", {})},
    })


@router.post("/parasut/connect")
def parasut_connect(user: AuthUser = Depends(finance_user)) -> dict[str, str]:
    """Paraşüt onay adresi; panel kullanıcıyı oraya yönlendirir."""
    from pusula.finance.providers import parasut

    if not parasut.configured():
        raise HTTPException(status_code=400, detail="Paraşüt uygulama bilgileri (PARASUT_*) Vercel'de tanımlı değil")
    with connect() as conn:
        url = parasut.start_connect(conn, user.email)
    return {"url": url}


@oauth_router.get("/api/parasut/callback", include_in_schema=False)
def parasut_callback(state: str = "", code: str = "", error: str = "") -> RedirectResponse:
    import httpx

    from pusula.finance.providers import parasut
    from pusula.finance.providers.base import ProviderError

    result = "hata"
    if code and state and not error:
        try:
            with connect() as conn, httpx.Client(timeout=30) as http:
                parasut.finish_connect(conn, http, state, code)
            result = "ok"
        except ProviderError:
            result = "hata"
    return RedirectResponse(f"/#/finans/hesaplar?parasut={result}", status_code=303)

