import { Fragment, useCallback, useEffect, useState } from "react";

import { api } from "./api";
import { Logo } from "./components/Logo";
import { NavIcon } from "./components/NavIcon";
import { PasswordModal } from "./components/PasswordModal";
import { FinancePage, type FinanceTab } from "./finance/FinancePage";
import { CeoSummaryPage } from "./pages/CeoSummary";
import { BoardPage } from "./pages/Board";
import { ComparePage } from "./pages/Compare";
import { ConversationsPage } from "./pages/Conversations";
import { LivePage } from "./pages/Live";
import { LoginPage } from "./pages/Login";
import { KatalogPage } from "./pages/Katalog";
import { MentorKpiPage } from "./pages/MentorKpi";
import { MentorLivePage } from "./pages/MentorLive";
import { MentorPrimPage } from "./pages/MentorPrim";
import { RecoPrimPage } from "./pages/RecoPrim";
import { ReportsPage } from "./pages/Reports";
import { RetentionPage } from "./pages/Retention";
import { SalesOverviewPage } from "./pages/SalesOverview";
import { SatiCanPage, SatiCanTalkPage } from "./pages/SatiCan";
import { SatiCanCallsPage } from "./pages/SatiCanQueue";
import { TicketsPage } from "./pages/Tickets";
import { UsersPage } from "./pages/Users";
import { GozcuPage } from "./pages/Gozcu";
import { AREA_LABEL, GOZCU_ROUTE, GROUP_LABEL, PART_LABEL, PART_PARENT, PARTS, SUPPORT_ROUTE, TABS, USERS_KEY, tabOf, type Area, type FinanceGroup, type TabDef } from "./perms";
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
  // "?parasut=ok" gibi ekler sekmeyi değiştirmez (sayfa kendisi okur).
  const hash = window.location.hash.replace(/^#\/?/, "").split("?")[0];
  if (MOVED[hash]) return MOVED[hash];
  return ALL_ROUTES.includes(hash) || hash === USERS_KEY || hash === GOZCU_ROUTE || hash === SUPPORT_ROUTE ? hash : "";
}

/** Sunucu perms göndermiyorsa (eski sürüm) rolden çıkarılır. */
// Menünün daraltılmış hali tarayıcıda hatırlanır (yalnız kolaylık).
// Tema: varsayılan açık; kişi menüden koyuya geçer (tarayıcıda hatırlanır, yalnız kolaylık).
type Theme = "light" | "dark";
function readTheme(): Theme {
  try {
    return window.localStorage.getItem("pusula.tema") === "koyu" ? "dark" : "light";
  } catch {
    return "light";
  }
}

function readCollapsed(): boolean {
  try {
    return window.localStorage.getItem("pusula.menu") === "dar";
  } catch {
    return false;
  }
}

// Menüdeki alt başlıklar (edinme, Re-Co, mentorluk, tablolar…) açılır kapanır; kişinin seçimi tarayıcıda kalır.
// Seçim yapılmamış grup yalnız açık sayfayı içeriyorsa açık gelir. Bir grup açılınca diğerleri kapanır.
function readOpenGroups(): Record<string, boolean> {
  try {
    return JSON.parse(window.localStorage.getItem("pusula.menu.gruplar") ?? "{}") as Record<string, boolean>;
  } catch {
    return {};
  }
}

function permsOf(me: Me): Set<string> {
  if (me.perms) return new Set(me.perms);
  const sales = TABS.satis.filter((t) => me.role === "admin" || (t.key !== "satis/ceo" && t.key !== "satis/genel" && t.part !== "reco" && t.part !== "mentorluk" && t.part !== "isgel" && t.part !== "satican")).map((t) => t.key);
  const finance = me.finance ? TABS.finans.map((t) => t.key) : [];
  return new Set([...sales, ...finance, ...(me.role === "admin" ? [USERS_KEY] : [])]);
}

export function App() {
  const [me, setMe] = useState<Me | null | undefined>(undefined);
  const [hashRoute, setRoute] = useState<string>(readRoute);
  const [pwOpen, setPwOpen] = useState(false);
  const [collapsed, setCollapsed] = useState(readCollapsed);
  const [theme, setTheme] = useState<Theme>(readTheme);
  const [openGroups, setOpenGroups] = useState(readOpenGroups);
  const setGroupOpen = (id: string, open: boolean, all: string[]) =>
    setOpenGroups((o) => {
      const next = open ? Object.fromEntries(all.map((g) => [g, g === id])) : { ...o, [id]: false };
      try {
        window.localStorage.setItem("pusula.menu.gruplar", JSON.stringify(next));
      } catch {
        /* gizli pencere vb. */
      }
      return next;
    });
  useEffect(() => {
    document.documentElement.dataset.theme = theme;
  }, [theme]);
  const toggleTheme = () => {
    const next: Theme = theme === "dark" ? "light" : "dark";
    setTheme(next);
    try {
      window.localStorage.setItem("pusula.tema", next === "dark" ? "koyu" : "acik");
    } catch {
      /* gizli pencere vb. */
    }
  };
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
    (route === USERS_KEY || route === GOZCU_ROUTE ? perms.has(USERS_KEY) : [...TABS.satis, ...TABS.finans].some((t) => t.route === route && perms.has(t.key)));
  // Yetkisiz adres elle yazılırsa ilk izinli sekmeye düşer.
  const first = ALL_ROUTES.find(allowed) ?? (perms.has(USERS_KEY) ? USERS_KEY : null);
  const route = hashRoute && allowed(hashRoute) ? hashRoute : first;
  const area = route ? areaOf(route) : "satis";

  // Ortak koyu tema finance/finance.css içinde; kökte bölüm işareti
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

  // Üst sekmesine yetkisi olan kişide alt sekme menüde ayrı satır değildir (geçiş çubuğunda durur).
  const parentAllowed = (t: TabDef) => !!t.under && perms.has(tabOf(t.under)?.key ?? "");
  const inMenu = (t: TabDef) => perms.has(t.key) && !t.admin && !parentAllowed(t);
  const current = route ? tabOf(route) : undefined;
  const activeRoute = current && parentAllowed(current) ? current.under : route;
  // Sayfanın üstündeki geçiş çubuğu: üst sekme ve gömülü olmayan alt sekmeleri (yetkili olanlar).
  const familyRoot = current ? (parentAllowed(current) ? current.under : current.route) : undefined;
  const family = familyRoot
    ? [...TABS.satis, ...TABS.finans]
        .filter((t) => (t.route === familyRoot || (t.under === familyRoot && !t.embed)) && perms.has(t.key))
        .sort((x, y) => Number(y.route === familyRoot) - Number(x.route === familyRoot))
    : [];
  const adminTabs = TABS.finans.filter((t) => t.admin && perms.has(t.key));

  // Menü: ana başlık bölüm (satış / finans operasyonu); satışın altında önce kısımsız Genel,
  // sonra kısımlar (müşteri edinme, Re-Co, mentorluk, yapay zekâ satışçı) alt başlıkla durur; Re-Co ve mentorluk
  // "Müşteriyi elde tutma" çatısının altında. Finansta Genel ve
  // Seyir defterinden sonra üç temel tablo (gelir, nakit akış, bilanço) bir arada, kalanlar "Diğer".
  const sections: { area: Area; parts: { id: string; title: string | null; tabs: TabDef[]; parent?: string }[] }[] = [
    {
      area: "satis" as Area,
      parts: [
        { id: "satis-genel", title: null, tabs: TABS.satis.filter((t) => !t.part && inMenu(t)) },
        ...PARTS.map((p) => ({
          id: p,
          title: PART_LABEL[p],
          parent: PART_PARENT[p],
          tabs: TABS.satis.filter((t) => t.part === p && inMenu(t)),
        })),
      ],
    },
    {
      area: "finans" as Area,
      parts: [
        { id: "finans", title: null, tabs: TABS.finans.filter((t) => !t.group && inMenu(t)) },
        ...(["tablolar", "diger"] as FinanceGroup[]).map((g) => ({
          id: `finans-${g}`,
          title: GROUP_LABEL[g],
          tabs: TABS.finans.filter((t) => t.group === g && inMenu(t)),
        })),
      ],
    },
  ]
    .map((s) => ({ ...s, parts: s.parts.filter((p) => p.tabs.length) }))
    .filter((s) => s.parts.length);
  const groups = sections.flatMap((s) => s.parts);
  const groupIds = groups.filter((g) => g.title).map((g) => g.id);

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
            {sections.map((s) => (
              <div key={s.area} className={`side-section ${s.area}`}>
                <div className="side-head">{AREA_LABEL[s.area]}</div>
                {s.parts.map((g, i) => {
                  const holdsActive = g.tabs.some((t) => t.route === activeRoute);
                  const open = !g.title || (openGroups[g.id] ?? holdsActive);
                  const umbrella = g.parent && g.parent !== s.parts[i - 1]?.parent ? g.parent : null;
                  return (
                    <Fragment key={g.id}>
                    {umbrella ? <div className="side-umbrella">{umbrella}</div> : null}
                    <div className={`side-group${g.title ? " sub" : ""}${g.parent ? " nested" : ""}${open ? "" : " shut"}`}>
                      {g.title ? (
                        <button className={`side-title${holdsActive && !open ? " holds" : ""}`} onClick={() => setGroupOpen(g.id, !open, groupIds)} aria-expanded={open}>
                          <span className="chev" aria-hidden>
                            ›
                          </span>
                          {g.title}
                        </button>
                      ) : null}
                    {g.tabs.map((t) => (
                      <a key={t.key} href={`#/${t.route}`} title={t.nav ?? t.label} aria-current={activeRoute === t.route ? "page" : undefined}>
                        <NavIcon name={t.route} />
                        <span className="lbl">{t.nav ?? t.label}</span>
                      </a>
                    ))}
                    </div>
                    </Fragment>
                  );
                })}
              </div>
            ))}
            {perms.has(USERS_KEY) || adminTabs.length ? (
              <div className="side-section">
                <div className="side-head">Yönetim</div>
                <div className="side-group">
                  {perms.has(USERS_KEY) ? (
                    <a href={`#/${USERS_KEY}`} title="Kullanıcılar ve yetkiler" aria-current={route === USERS_KEY ? "page" : undefined}>
                      <NavIcon name={USERS_KEY} />
                      <span className="lbl">Kullanıcılar ve yetkiler</span>
                    </a>
                  ) : null}
                  {perms.has(USERS_KEY) ? (
                    <a href={`#/${GOZCU_ROUTE}`} title="Gözcü · tutarlılık denetimi" aria-current={route === GOZCU_ROUTE ? "page" : undefined}>
                      <NavIcon name={GOZCU_ROUTE} />
                      <span className="lbl">Gözcü</span>
                    </a>
                  ) : null}
                  {adminTabs.map((t) => (
                    <a key={t.key} href={`#/${t.route}`} title={t.nav ?? t.label} aria-current={route === t.route ? "page" : undefined}>
                      <NavIcon name={t.route} />
                      <span className="lbl">{t.nav ?? t.label}</span>
                    </a>
                  ))}
                </div>
              </div>
            ) : null}
            <div className="side-section">
              <div className="side-head">Destek</div>
              <div className="side-group">
                <a href={`#/${SUPPORT_ROUTE}`} title="Hata / istek bildir" aria-current={route === SUPPORT_ROUTE ? "page" : undefined}>
                  <NavIcon name={SUPPORT_ROUTE} />
                  <span className="lbl">Hata / istek bildir</span>
                </a>
              </div>
            </div>
          </nav>
          <div className="side-user">
            <div className="side-name" title={me.email}>
              {me.full_name ?? me.email}
            </div>
            <div className="side-actions">
              <button className="btn theme-btn" onClick={toggleTheme} title={theme === "dark" ? "Açık temaya geç" : "Koyu temaya geç"}>
                <NavIcon name={theme === "dark" ? "acik" : "koyu"} />
                {theme === "dark" ? "Açık" : "Koyu"}
              </button>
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
          {family.length > 1 ? (
            <div className="seg sub-tabs" role="tablist" aria-label="Alt sekmeler">
              {family.map((t) => (
                <a key={t.key} role="tab" href={`#/${t.route}`} aria-selected={route === t.route}>
                  {t.sub ?? t.label}
                </a>
              ))}
            </div>
          ) : null}
          {route === null ? (
            <div className="empty">Henüz hiçbir sekmeye yetkiniz yok. Pusula yöneticisinden yetki isteyin.</div>
          ) : route === "genel" ? (
            <SalesOverviewPage />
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
          ) : route === "elde-gorusmeler" ? (
            <ConversationsPage me={me} team="elde" />
          ) : route === "mentor-canli" ? (
            <MentorLivePage />
          ) : route === "mentor-prim" ? (
            <MentorPrimPage />
          ) : route === "mentor-kpi" ? (
            <MentorKpiPage />
          ) : route === "katalog" ? (
            <KatalogPage />
          ) : route === "reco-prim" ? (
            <RecoPrimPage />
          ) : route === "satican" ? (
            <SatiCanPage />
          ) : route === "satican-arama" ? (
            <SatiCanCallsPage />
          ) : route === "satican-gorus" ? (
            <SatiCanTalkPage me={me} />
          ) : route === "elde-tutma" ? (
            <RetentionPage />
          ) : route === "ceo" ? (
            <CeoSummaryPage />
          ) : route === SUPPORT_ROUTE ? (
            <TicketsPage me={me} pages={groups.flatMap((g) => g.tabs.map((t) => t.label))} />
          ) : route === USERS_KEY ? (
            <UsersPage me={me} perms={perms} />
          ) : route === GOZCU_ROUTE ? (
            <GozcuPage />
          ) : (
            // Tek bileşen: sekme değişince şirket ve tarih seçimi korunur
            <FinancePage tab={route.slice("finans/".length) as FinanceTab} alerts={perms.has("finans/uyarilar")} />
          )}
        </main>
      </div>
      {pwOpen ? <PasswordModal first={me.must_change === true} onClose={() => setPwOpen(false)} onDone={loadMe} /> : null}
    </div>
  );
}
