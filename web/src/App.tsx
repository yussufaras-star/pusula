import { useCallback, useEffect, useState } from "react";

import { api } from "./api";
import { Logo } from "./components/Logo";
import { PasswordModal } from "./components/PasswordModal";
import { FinancePage, type FinanceTab } from "./finance/FinancePage";
import { CeoSummaryPage } from "./pages/CeoSummary";
import { BoardPage } from "./pages/Board";
import { ComparePage } from "./pages/Compare";
import { ConversationsPage } from "./pages/Conversations";
import { LivePage } from "./pages/Live";
import { LoginPage } from "./pages/Login";
import { ReportsPage } from "./pages/Reports";
import { RetentionPage } from "./pages/Retention";
import { TicketsPage } from "./pages/Tickets";
import { UsersPage } from "./pages/Users";
import { AREA_LABEL, PART_LABEL, SUPPORT_ROUTE, TABS, USERS_KEY, type Area, type SalesPart, type TabDef } from "./perms";
import type { Me } from "./types";

// Pusula iki bölümdür: satış operasyonu ve finans operasyonu. Kişi yalnız
// yetkisi olan sekmeleri görür (me.perms); sunucu da ayrıca korur.
const ALL_ROUTES = [...TABS.satis, ...TABS.finans].map((t) => t.route);

function areaOf(route: string): Area {
  return route.startsWith("finans/") ? "finans" : "satis";
}

// Birleştirilen eski sekmelerin adresleri (yer imleri, Cliq bağlantıları) yeni yerine gider.
const MOVED: Record<string, string> = {
  finans: "finans/genel",
  "finans/ozet": "finans/genel",
  "finans/kararlar": "finans/genel",
  "finans/sirketler-arasi": "finans/akis",
  "finans/duzenli": "finans/projeksiyon",
};

function readRoute(): string {
  const hash = window.location.hash.replace(/^#\/?/, "");
  if (MOVED[hash]) return MOVED[hash];
  return ALL_ROUTES.includes(hash) || hash === USERS_KEY || hash === SUPPORT_ROUTE ? hash : "";
}

/** Sunucu perms göndermiyorsa (eski sürüm) rolden çıkarılır. */
// Menünün daraltılmış hali tarayıcıda hatırlanır (yalnız kolaylık).
function readCollapsed(): boolean {
  try {
    return window.localStorage.getItem("pusula.menu") === "dar";
  } catch {
    return false;
  }
}

function permsOf(me: Me): Set<string> {
  if (me.perms) return new Set(me.perms);
  const sales = TABS.satis.filter((t) => me.role === "admin" || (t.key !== "satis/ceo" && t.part !== "elde")).map((t) => t.key);
  const finance = me.finance ? TABS.finans.map((t) => t.key) : [];
  return new Set([...sales, ...finance, ...(me.role === "admin" ? [USERS_KEY] : [])]);
}

export function App() {
  const [me, setMe] = useState<Me | null | undefined>(undefined);
  const [hashRoute, setRoute] = useState<string>(readRoute);
  const [pwOpen, setPwOpen] = useState(false);
  const [collapsed, setCollapsed] = useState(readCollapsed);
  const toggleMenu = useCallback(() => {
    setCollapsed((c) => {
      try {
        window.localStorage.setItem("pusula.menu", c ? "acik" : "dar");
      } catch {
        /* gizli pencere vb. */
      }
      return !c;
    });
  }, []);
  // Klavye: "[" menüyü daraltır / açar (yazı alanındayken değil).
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      const el = e.target as HTMLElement | null;
      if (e.key !== "[" || e.ctrlKey || e.metaKey || e.altKey) return;
      if (el && (el.isContentEditable || ["INPUT", "TEXTAREA", "SELECT"].includes(el.tagName))) return;
      toggleMenu();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [toggleMenu]);

  const loadMe = useCallback(() => {
    api<Me>("/api/me")
      .then(setMe)
      .catch(() => setMe(null));
  }, []);

  useEffect(loadMe, [loadMe]);
  // Kullanım ölçümü: sekme önde ve kişi son 5 dk içinde fare / klavye kullandıysa dakikada bir sinyal.
  const signedIn = me ? me.email : null;
  const viewing = Boolean(me?.viewer);
  useEffect(() => {
    if (!signedIn || viewing) return;
    let last = Date.now();
    const mark = () => {
      last = Date.now();
    };
    const events = ["mousemove", "keydown", "scroll", "click", "touchstart"] as const;
    events.forEach((e) => window.addEventListener(e, mark, { passive: true }));
    const id = window.setInterval(() => {
      if (document.visibilityState !== "visible" || Date.now() - last > 5 * 60_000) return;
      api("/api/activity", { method: "POST", body: JSON.stringify({ page: readRoute() || "canli" }) }).catch(() => undefined);
    }, 60_000);
    return () => {
      window.clearInterval(id);
      events.forEach((e) => window.removeEventListener(e, mark));
    };
  }, [signedIn, viewing]);
  // Yöneticinin verdiği ilk şifreyle giren temsilciden kendi şifresini belirlemesi istenir.
  useEffect(() => {
    if (me?.must_change) setPwOpen(true);
  }, [me?.must_change]);
  useEffect(() => {
    const onHash = () => setRoute(readRoute());
    window.addEventListener("hashchange", onHash);
    return () => window.removeEventListener("hashchange", onHash);
  }, []);

  const perms = me ? permsOf(me) : new Set<string>();
  // Destek talepleri herkese açık (yetki gerektirmez).
  const allowed = (route: string) =>
    route === SUPPORT_ROUTE ||
    (route === USERS_KEY ? perms.has(USERS_KEY) : [...TABS.satis, ...TABS.finans].some((t) => t.route === route && perms.has(t.key)));
  // Yetkisiz adres elle yazılırsa ilk izinli sekmeye düşer.
  const first = ALL_ROUTES.find(allowed) ?? (perms.has(USERS_KEY) ? USERS_KEY : null);
  const route = hashRoute && allowed(hashRoute) ? hashRoute : first;
  const area = route ? areaOf(route) : "satis";

  // Finans bölümünün kendi teması var (finance/finance.css): kökte bölüm işareti
  const financeArea = area === "finans";
  useEffect(() => {
    document.documentElement.dataset.area = financeArea ? "finans" : "satis";
  }, [financeArea]);
  // Dar ekranda menü yatay kayar: açık sekme görünür kalsın.
  useEffect(() => {
    document.querySelector('.side-nav a[aria-current="page"]')?.scrollIntoView({ block: "nearest", inline: "center" });
  }, [route]);

  if (me === undefined) return null;
  if (me === null) return <LoginPage onDone={loadMe} />;

  async function logout() {
    await api("/api/logout", { method: "POST" }).catch(() => undefined);
    setMe(null);
  }

  // Satış operasyonu menüde iki kısımdır: müşteri edinme ve müşteriyi elde tutma.
  const groups: { id: string; title: string; tabs: TabDef[] }[] = [
    ...(["edinme", "elde"] as SalesPart[]).map((p) => ({
      id: p,
      title: PART_LABEL[p],
      tabs: TABS.satis.filter((t) => t.part === p && perms.has(t.key)),
    })),
    { id: "finans", title: AREA_LABEL.finans, tabs: TABS.finans.filter((t) => perms.has(t.key)) },
  ].filter((g) => g.tabs.length);

  return (
    <div className="shell">
      {me.viewer ? (
        <div className="view-banner" role="status">
          <span>
            <strong>{me.full_name ?? me.email}</strong> olarak görüntülüyorsunuz · temsilcinin gördüğü panel, değişiklik yapılamaz
          </span>
          <button
            className="btn"
            onClick={() =>
              api("/api/view-as/stop", { method: "POST" })
                .then(() => {
                  window.location.hash = "#/kullanicilar";
                  window.location.reload();
                })
                .catch(() => undefined)
            }
          >
            Yönetici ekranına dön
          </button>
        </div>
      ) : null}
      <div className={`frame${collapsed ? " collapsed" : ""}`}>
        <aside className="sidebar">
          <div className="side-top">
            {collapsed ? (
              <>
                <button className="side-toggle brand-btn" onClick={toggleMenu} title="Menüyü aç  [" aria-label="Menüyü aç" aria-expanded={false}>
                  <Logo />
                </button>
                <button className="side-toggle" onClick={toggleMenu} title="Menüyü aç  [" aria-hidden tabIndex={-1}>
                  »
                </button>
              </>
            ) : (
              <>
                <div className="brand">
                  <Logo /> Pusula
                </div>
                <button className="side-toggle" onClick={toggleMenu} title="Menüyü daralt  [" aria-label="Menüyü daralt" aria-expanded>
                  «
                </button>
              </>
            )}
          </div>
          <nav className="side-nav" aria-label="Sekmeler">
            {groups.map((g) => (
              <div key={g.id} className="side-group">
                <div className="side-title">{g.title}</div>
                {g.tabs.map((t) => (
                  <a key={t.key} href={`#/${t.route}`} aria-current={route === t.route ? "page" : undefined}>
                    {t.nav ?? t.label}
                  </a>
                ))}
              </div>
            ))}
            {perms.has(USERS_KEY) ? (
              <div className="side-group">
                <div className="side-title">Yönetim</div>
                <a href={`#/${USERS_KEY}`} aria-current={route === USERS_KEY ? "page" : undefined}>
                  Kullanıcılar ve yetkiler
                </a>
              </div>
            ) : null}
            <div className="side-group">
              <div className="side-title">Destek</div>
              <a href={`#/${SUPPORT_ROUTE}`} aria-current={route === SUPPORT_ROUTE ? "page" : undefined}>
                Hata / istek bildir
              </a>
            </div>
          </nav>
          <div className="side-user">
            <div className="side-name" title={me.email}>
              {me.full_name ?? me.email}
            </div>
            <div className="side-actions">
              {me.own_password ? (
                <button className="btn" onClick={() => setPwOpen(true)}>
                  Şifremi değiştir
                </button>
              ) : null}
              <button className="btn" onClick={logout}>
                Çıkış
              </button>
            </div>
          </div>
        </aside>
        <main className="main">
          {route === null ? (
            <div className="empty">Henüz hiçbir sekmeye yetkiniz yok. Pusula yöneticisinden yetki isteyin.</div>
          ) : route === "canli" ? (
            <LivePage me={me} />
          ) : route === "karsilastir" ? (
            <ComparePage me={me} />
          ) : route === "raporlar" ? (
            <ReportsPage me={me} />
          ) : route === "gorusmeler" ? (
            <ConversationsPage me={me} />
          ) : route === "pano" ? (
            <BoardPage me={me} />
          ) : route === "elde-tutma" ? (
            <RetentionPage />
          ) : route === "ceo" ? (
            <CeoSummaryPage />
          ) : route === SUPPORT_ROUTE ? (
            <TicketsPage me={me} pages={groups.flatMap((g) => g.tabs.map((t) => t.label))} />
          ) : route === USERS_KEY ? (
            <UsersPage me={me} perms={perms} />
          ) : (
            // Tek bileşen: sekme değişince şirket ve tarih seçimi korunur
            <FinancePage tab={route.slice("finans/".length) as FinanceTab} />
          )}
        </main>
      </div>
      {pwOpen ? <PasswordModal first={me.must_change === true} onClose={() => setPwOpen(false)} onDone={loadMe} /> : null}
    </div>
  );
}
