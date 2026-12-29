// Yalnız `npm run dev:mock`: veritabanı olmadan arayüz geliştirme. Üretime girmez.
import type {
  CompareSide,
  Gap,
  HourRow,
  Kpis,
  LivePayload,
  MeetingItem,
  Meetings,
  Me,
  NudgeItem,
  Portfolio,
  ReportRow,
  SalesReport,
  RepCard,
  RepStatus,
  Segment,
} from "../src/types";
import { mockFinance } from "./finance";
import { mockOkr } from "./okr";

const REPS: [string, string, number][] = [
  ["r1", "Ayşe Yılmaz", 1.15],
  ["r2", "Mehmet Kaya", 0.62],
  ["r3", "Zeynep Demir", 0.95],
  ["r4", "Can Öztürk", 0.82],
  ["r5", "Elif Şahin", 0.0],
];

function rng(seed: number) {
  let s = seed;
  return () => {
    s = (s * 16807) % 2147483647;
    return s / 2147483647;
  };
}

function kpis(arama: number, avail: number, r: () => number, nReps = 1): Kpis {
  const temas = Math.round(arama * (0.28 + r() * 0.1));
  const donus = Math.round(temas * 0.15);
  const payda = Math.round(arama * 0.8);
  const randevu = Math.round(temas * 0.25);
  const katildi = Math.round(randevu * 0.7);
  const sureOrt = 140 + r() * 80;
  const callSec = temas * sureOrt + (arama - temas) * 20;
  const busy = callSec / 60 + katildi * 30 + (arama - temas) * 0.5 + temas * 1.5 + arama / 3;
  const mesai = avail * nReps;
  const mola = Math.min(75 * nReps, Math.max(mesai - busy, 0) * 0.5);
  const kayip = Math.max(mesai - busy - mola, 0);
  return {
    arama,
    giden_temas: temas,
    donus,
    gelen: Math.round(donus / 2),
    ulasilan: temas + donus,
    lead_payda: payda,
    lead_pay: Math.round(payda * 0.36),
    ulasma_orani: payda ? Math.round((360 * (0.9 + r() * 0.2))) / 10 : null,
    randevu,
    katildi,
    katilmadi: randevu - katildi,
    sonuc_girilmedi: 0,
    katilim_orani: randevu ? Math.round((katildi / randevu) * 1000) / 10 : null,
    katilim_payda: randevu,
    whatsapp: Math.round(arama * 0.2),
    sure_toplam: temas * sureOrt,
    sure_ort: temas ? sureOrt : null,
    sure_tipik: temas ? sureOrt * 0.85 : null,
    call_sec: callSec,
    meet_dk: katildi * 30,
    dolu_dk: Math.min(busy, mesai),
    mola_dk: mola,
    kayip_dk: kayip,
    girilmemis_dk: 0,
    muaf_dk: 0,
    kesinti_dk: 0,
    telafi_dk: 0,
    toplanti_dk: Math.round(busy * 0.2),
    mesai_dk: mesai,
    doluluk: mesai ? Math.round((Math.min(busy, mesai) / (Math.min(busy, mesai) + kayip)) * 1000) / 10 : null,
    n_reps: nReps,
  };
}

function sum(rows: Kpis[], avail: number, nReps: number): Kpis {
  const r = rng(7);
  const arama = rows.reduce((a, k) => a + k.arama, 0);
  const out = kpis(arama, avail, r, nReps);
  out.sonuc_girilmedi = 2;
  return out;
}

const iso = (d: Date) => d.toISOString();

/** Örnek şerit: dolu bloklar, öğlen uzun boşluk (mola), aralarda kayıp. */
function timeline(perf: number, at: (h: number, m: number) => Date, nowHour: number, minute: number, r: () => number) {
  if (perf === 0) return { timeline: [], gaps: [] };
  const end = nowHour * 60 + minute;
  const segs: Segment[] = [];
  let t = 9 * 60;
  while (t < end) {
    const busy = Math.round(20 + r() * 60 * perf);
    const gap = t > 12 * 60 + 20 && t < 13 * 60 ? 60 : Math.round(r() * 25 * (1.4 - Math.min(perf, 1.2)));
    const b = Math.min(t + busy, end);
    segs.push({
      start: iso(at(Math.floor(t / 60), t % 60)),
      end: iso(at(Math.floor(b / 60), b % 60)),
      kind: busy > 50 ? "toplanti" : "dolu",
    });
    const g = Math.min(b + gap, end);
    if (g > b) {
      segs.push({
        start: iso(at(Math.floor(b / 60), b % 60)),
        end: iso(at(Math.floor(g / 60), g % 60)),
        kind: gap >= 40 ? "mola" : gap >= 18 ? "girilmemis" : "kayip",
      });
    }
    t = g;
  }
  const gaps: Gap[] = segs
    .filter((s) => s.kind !== "dolu" && s.kind !== "toplanti")
    .map((s) => ({ ...s, minutes: (new Date(s.end).getTime() - new Date(s.start).getTime()) / 60000 }))
    .filter((g) => g.minutes >= 5)
    .sort((a, b) => b.minutes - a.minutes)
    .slice(0, 5);
  return { timeline: segs, gaps };
}

function live(): LivePayload {
  const now = new Date();
  const local = new Date(now.toLocaleString("en-US", { timeZone: "Europe/Istanbul" }));
  const nowHour = Math.min(Math.max(local.getHours(), 9), 17);
  const minute = local.getHours() >= 9 && local.getHours() < 18 ? local.getMinutes() : 59;
  const hours = Array.from({ length: 9 }, (_, i) => 9 + i);
  const at = (h: number, m: number) => new Date(now.getTime() - ((nowHour - h) * 60 + (minute - m)) * 60000);

  const cards: RepCard[] = REPS.map(([id, name, perf], idx) => {
    const r = rng(idx + 3);
    const hourRows: HourRow[] = hours.map((h) => {
      const done = h < nowHour;
      const base = h >= 11 && h < 14 ? 4 : 11;
      const frac = h < nowHour ? 1 : h === nowHour ? minute / 60 : 0;
      const arama = Math.round(base * perf * frac * (0.8 + r() * 0.4));
      return {
        hour: h,
        done,
        today: kpis(arama, 52 * frac, r),
        expected: kpis(base, 52, r),
      };
    });
    const arama = hourRows.reduce((a, h) => a + h.today.arama, 0);
    const expArama = hourRows.reduce(
      (a, h) => a + (h.hour < nowHour ? h.expected.arama : h.hour === nowHour ? (h.expected.arama * minute) / 60 : 0),
      0,
    );
    const avail = ((nowHour - 9) * 60 + minute) * (465 / 540);
    const idle = [4, 38, 17, 9, null][idx];
    const status: RepStatus = perf === 0 ? "baslamadi" : idle! >= 30 ? "hareketsiz" : idle! >= 15 ? "bosta" : "aktif";
    const last = idle === null ? null : iso(new Date(now.getTime() - idle * 60000));
    return {
      rep_id: id,
      name,
      today: kpis(arama, avail, r),
      expected: kpis(Math.round(expArama * 10) / 10, avail, r),
      first_at: perf === 0 ? null : iso(at(9, 4 + idx * 3)),
      last_active_at: perf === 0 ? null : last,
      last_call_at: perf === 0 ? null : last,
      last_meeting_at: null,
      last_whatsapp_at: null,
      last_crm_at: perf === 0 || idx === 1 ? null : iso(new Date(now.getTime() - (idx + 2) * 7 * 60000)),
      idle_min: perf === 0 ? ((nowHour - 9) * 60 + minute) : idle,
      status: LEAVES.has(id) ? "izinli" : idx === 2 ? "toplantida" : status,
      on_leave: LEAVES.has(id),
      excused: EXCUSED.filter((x) => x.rep_id === id).map(({ rep_id: _, ...x }) => x),
      time_entries: [],
      hours: hourRows,
      ...timeline(perf, at, nowHour, minute, r),
    };
  });

  for (const c of cards) {
    if (c.on_leave) {
      c.target = {};
      continue;
    }
    const share = c.expected.arama / 90;
    const bonus = c.rep_id === "r2" ? 4 : 0;
    const byNow = Math.round((45 * share + bonus) * 10) / 10;
    c.target = {
      arama: { daily: 45 + bonus, by_now: byNow, source: "standart", actual: c.today.arama, bonus },
      ulasilan: { daily: (45 + bonus) * 0.7, by_now: Math.round(byNow * 7) / 10, source: "standart", actual: c.today.ulasilan },
      ulasma_orani: { daily: 70, by_now: 70, source: "standart", actual: c.today.ulasma_orani },
      randevu: { daily: 4, by_now: Math.round(4 * share * 10) / 10, source: "ortalama", actual: c.today.randevu },
      doluluk: { daily: 80, by_now: 80, source: "standart", actual: c.today.doluluk },
    };
  }
  const teamTarget = (["arama", "ulasilan", "randevu"] as const).reduce(
    (acc, m) => {
      const items = cards.map((c) => c.target?.[m]).filter((t) => t !== undefined);
      acc[m] = {
        daily: items.reduce((a, t) => a + t.daily, 0),
        by_now: Math.round(items.reduce((a, t) => a + t.by_now, 0) * 10) / 10,
        source: "standart",
        actual: null,
      };
      return acc;
    },
    {} as NonNullable<RepCard["target"]>,
  );
  teamTarget.ulasma_orani = { daily: 70, by_now: 70, source: "standart", actual: null };
  teamTarget.doluluk = { daily: 80, by_now: 80, source: "standart", actual: null };

  const avail = ((nowHour - 9) * 60 + minute) * (465 / 540);
  const n = cards.length;
  const teamHours: HourRow[] = hours.map((h, i) => ({
    hour: h,
    done: h < nowHour,
    today: sum(cards.map((c) => c.hours[i].today), 52, n),
    expected: sum(cards.map((c) => c.hours[i].expected), 52, n),
  }));
  return {
    day: local.toISOString().slice(0, 10),
    now: iso(now),
    is_today: true,
    in_shift: true,
    data_as_of: iso(new Date(now.getTime() - 4 * 60000)),
    crm_tracking: true,
    history_days: 64,
    team: {
      today: sum(cards.map((c) => c.today), avail, n),
      expected: sum(cards.map((c) => c.expected), avail, n),
      target: teamTarget,
    },
    hours: teamHours,
    reps: cards,
    idle_thresholds: { warn: 15, alert: 30 },
    meetings: mockMeetings(cards.map((c) => c.rep_id), now),
    portfolio: mockPortfolio(now),
  };
}

const NAMES: Record<string, string> = {
  team: "Ekip toplamı",
  avg: "Temsilci ortalaması",
  ...Object.fromEntries(REPS.map(([id, name]) => [id, name])),
};

function compareSide(q: URLSearchParams, p: "a" | "b"): CompareSide {
  const first = q.get(`${p}_from`) ?? "";
  const last = q.get(`${p}_to`) ?? first;
  const subject = q.get(`${p}_subject`) ?? "team";
  const perf = REPS.find(([id]) => id === subject)?.[2] ?? 1;
  const n = subject === "team" ? REPS.length : 1;
  const seed = [...first + subject].reduce((a, c) => a + c.charCodeAt(0), 0);
  const r = rng(seed);
  const oneDay = q.get("a_from") === q.get("a_to") && q.get("b_from") === q.get("b_to");
  const buckets: (number | string)[] = [];
  if (oneDay) for (let h = 9; h < 18; h++) buckets.push(h);
  else {
    const d = new Date(`${first}T12:00:00Z`);
    const end = new Date(`${last}T12:00:00Z`);
    while (d <= end) {
      if (d.getUTCDay() !== 0) buckets.push(d.toISOString().slice(0, 10));
      d.setUTCDate(d.getUTCDate() + 1);
    }
  }
  const unit = (oneDay ? 10 : 85) * n * Math.max(perf, 0.3);
  const series = buckets.map((b) => ({
    bucket: b,
    partial: false,
    kpis: kpis(Math.round(unit * (0.7 + r() * 0.6)), (oneDay ? 52 : 465) * n, r, n),
  }));
  const arama = series.reduce((a, s) => a + s.kpis.arama, 0);
  const days = oneDay ? 1 : buckets.length;
  return {
    label: NAMES[subject] ?? subject,
    subject,
    first,
    last,
    cut: `${last}T18:00:00+03:00`,
    aligned: p === "b" && q.get("align") !== "false",
    work_days: days,
    n_reps: n,
    kpis: kpis(arama, 465 * days, r, n),
    series_group: oneDay ? "hour" : "day",
    series,
  };
}

function mockMeetings(repIds: string[], now: Date): Meetings {
  const states: MeetingItem["state"][] = ["geldi", "gelmedi", "geldi", "bilinmiyor", "gelmedi", "suruyor", "bekleniyor"];
  const names = ["Hakan Düz", "İlayda Ünaydın", "Seher Kaya", "Hilal Er", "Onur Tan", "Okan Tıraş", "Adem Kara"];
  const items: MeetingItem[] = [];
  repIds.slice(0, 4).forEach((rep, ri) => {
    for (let i = 0; i < 4 + ri; i++) {
      const state = states[(i + ri) % states.length];
      const start = new Date(now.getTime() - (5 - i) * 50 * 60000);
      items.push({
        rep_id: rep,
        start: start.toISOString(),
        planned_min: 30,
        customer: names[(i + ri * 2) % names.length],
        state,
        source: i % 3 ? "zoho_meeting" : "crm",
        crm_status: state === "geldi" ? "katildi" : state === "gelmedi" && i % 2 ? "katilmadi" : "sonuc_girilmedi",
        result_entered: state === "geldi" || (state === "gelmedi" && i % 2 === 1),
        mismatch: ri === 1 && i === 1,
        minutes: state === "geldi" ? 25 + i * 4 : state === "gelmedi" ? 10 : 0,
        call_after: state === "gelmedi" && i % 2 ? new Date(start.getTime() + 18 * 60000).toISOString() : null,
        wa_after: null,
        followed_up: state === "gelmedi" && i % 2 === 1,
      });
    }
  });
  const by_rep: Meetings["by_rep"] = {};
  for (const m of items) {
    const s = (by_rep[m.rep_id] ??= {
      planlanan: 0, gelen: 0, gelmeyen: 0, bilinmiyor: 0, bekleyen: 0, iptal: 0, sonuc_girilen: 0,
      sonuc_girilmemis: 0, toplam_dk: 0, aranan: 0, aranmayan: 0, uyumsuz: 0, katilim_orani: null,
    });
    s.planlanan++;
    s.toplam_dk += m.minutes;
    if (m.state === "geldi") s.gelen++;
    else if (m.state === "gelmedi") { s.gelmeyen++; m.followed_up ? s.aranan++ : s.aranmayan++; }
    else if (m.state === "bilinmiyor") s.bilinmiyor++;
    else s.bekleyen++;
    if (!["bekleniyor", "suruyor"].includes(m.state)) m.result_entered ? s.sonuc_girilen++ : s.sonuc_girilmemis++;
    if (m.mismatch) s.uyumsuz++;
  }
  for (const s of Object.values(by_rep)) {
    const d = s.gelen + s.gelmeyen;
    s.katilim_orani = d ? Math.round((1000 * s.gelen) / d) / 10 : null;
  }
  return { items, by_rep };
}

const LEAVES = new Set<string>(["r5"]);
const EXCUSED: { id: number; rep_id: string; start: string; end: string; reason: string | null }[] = [];

const STATUSES: [string, number][] = [
  ["Yeni Müşteri Adayı", 12],
  ["1.Arama-Ulaşılamadı", 80],
  ["Düşünmek İstiyor", 60],
  ["Nitelikli Değil-İlgisiz", 55],
  ["Randevu", 40],
  ["Aging", 35],
  ["Müsait Olmadığını Belirtti", 30],
  ["2.Arama-Ulaşılamadı", 25],
  ["Satış Fırsatı", 9],
  ["Almadı-Fiyat Şoku/Bütçe Yetersizliği", 18],
];

function reportRow(name: string, rep_id: string | undefined, perf: number, k = 1): ReportRow {
  const lead_payda = Math.round(620 * perf * k);
  const lead_pay = Math.round(lead_payda * (0.62 + perf * 0.06));
  const randevu = Math.round(lead_pay * (0.12 + perf * 0.04));
  const katildi = Math.round(randevu * 0.36);
  const satis = Math.round(lead_pay * 0.05 * perf);
  const ciro = satis * (30000 + perf * 4000);
  const base = kpis(Math.round(900 * perf * k), 4000 * k, rng(3));
  return {
    ...base,
    rep_id,
    name,
    lead_payda,
    lead_pay,
    ulasma_orani: lead_payda ? (100 * lead_pay) / lead_payda : null,
    randevu,
    katildi,
    katilim_orani: 36,
    satis,
    ciro,
    ort_satis: satis ? ciro / satis : null,
    toplanti_donus: lead_pay ? (100 * randevu) / lead_pay : null,
    satis_orani: lead_pay ? (100 * satis) / lead_pay : null,
    atanan: Math.round(700 * perf * k),
    dongu_gun: 6 + perf * 3,
    gunluk_arama: Math.round((900 * perf * k) / 11),
    gunluk_ciro: ciro / 11,
    work_days: 11,
    whatsapp: Math.round(80 * perf * k),
  };
}

function mockReport(): SalesReport {
  const reps = REPS.filter(([, , perf]) => perf > 0).map(([id, name, perf]) => reportRow(name, id, perf));
  const team = reportRow("Ekip", undefined, reps.length * 0.9);
  const avg = reportRow("Ortalama", undefined, 0.9);
  const months = ["Nisan", "Mayıs", "Haziran", "Temmuz", "Ağustos", "Eylül", "Ekim"];
  const ciro = [1375436, 1136657, 1652908, 1812934, 1509546, 3208348, 1064787];
  return {
    start: "2026-10-01",
    end: "2026-10-13",
    data_start: "2026-06-01",
    work_days: 11,
    reps,
    team,
    avg,
    ciro_monthly: months.map((m, i) => ({
      ay: `2026-${String(i + 4).padStart(2, "0")}-01`,
      ay_etiket: `${m} 2026`,
      satis: Math.round(ciro[i] / 33000),
      ciro: ciro[i],
      ortalama: 33000,
      kisi_basi: ciro[i] / 5,
    })),
    ciro_trend: mockTrend(reps.map((r) => r.rep_id ?? "")),
  };
}

function mockTrend(repIds: string[]) {
  const wk = [612000, 455000, 701000, 388000, 520000, 940000, 610000, 455000, 802000, 690000, 512000, 288000];
  const pct = (a: number, b: number) => (b ? Math.round((1000 * (a - b)) / b) / 10 : null);
  const td = (c: number, p: number) => ({ ciro: c, satis: Math.round(c / 33000), onceki_ciro: p, onceki_satis: Math.round(p / 33000),
    degisim: pct(c, p), satis_degisim: pct(c, p), bas: "2026-10-12", onceki_bas: "2026-10-05", onceki_bit: "2026-10-07" });
  const months = [1375436, 1136657, 1652908, 1812934, 1509546, 3208348, 1064787];
  return {
    haftalar: wk.map((c, i) => {
      const bas = new Date(Date.UTC(2026, 6, 27 + i * 7)).toISOString().slice(0, 10);
      const bit = new Date(Date.UTC(2026, 6, 33 + i * 7)).toISOString().slice(0, 10);
      return { bas, bit, satis: Math.round(c / 33000), ciro: c, degisim: i ? pct(c, wk[i - 1]) : null, suruyor: i === wk.length - 1 };
    }),
    aylar: months.map((c, i) => ({ ay: `2026-${String(i + 4).padStart(2, "0")}-01`, ay_etiket: `${["Nisan", "Mayıs", "Haziran", "Temmuz", "Ağustos", "Eylül", "Ekim"][i]} 2026`,
      satis: Math.round(c / 33000), ciro: c, degisim: i ? pct(c, months[i - 1]) : null, suruyor: i === months.length - 1 })),
    ayni_gune: { hafta: td(288000, 341000), ay: td(1064787, 1290000) },
    temsilci: Object.fromEntries(repIds.map((id, i) => [id, { hafta: td(40000 + i * 25000, 60000 + ((i * 37000) % 90000)), ay: td(150000 + i * 60000, 200000 + ((i * 53000) % 160000)) }])),
  };
}

function mockPortfolio(now: Date): Portfolio {
  const by_status = REPS.flatMap(([rep_id, , perf], i) =>
    STATUSES.map(([status, base]) => ({ rep_id, status, count: Math.max(0, Math.round(base * (0.6 + perf / 2) + i * 2 - 3)) })),
  );
  const untouched = [
    ["r2", "Kerim Temur", 2965, "2026-06-11T06:57:00Z"],
    ["r2", "Ayşe Menekşe", 410, null],
    ["r2", "Talha Ünverdi", 96, null],
    ["r2", "Mehmet Tavalı", 30, "2026-10-11T08:38:00Z"],
    ["r4", "Hakan Sadıkoğlu", 52, null],
    ["r4", "Derya Kurt", 27, "2026-10-11T12:10:00Z"],
    ["r1", "Selin Ak", 25, null],
  ].map(([rep_id, name, hours, last], i) => ({
    lead_id: String(i),
    rep_id: String(rep_id),
    name: String(name),
    hours: Number(hours),
    last_touch: last as string | null,
    assigned_at: new Date(now.getTime() - Number(hours) * 3600000).toISOString(),
  }));
  return { new_status: "Yeni Müşteri Adayı", untouched_hours: 24, by_status, untouched };
}

const NUDGES: NudgeItem[] = [
  {
    id: 2,
    rep_id: "r2",
    rep_name: REPS[1][1],
    created_at: new Date(Date.now() - 6 * 60000).toISOString(),
    body: `🧭 Pusula · 11:12
${REPS[1][1].split(" ")[0]}, bugün şu başlıklarda temponun gerisindesin:
- Arama: 14; bu saate kadar 26 bekleniyordu (günlük hedef 90)
- Doluluk: %48 (günlük hedef %70)
Mesai bitimine 6 sa 48 dk var; toparlamak için vakit var.`,
    ai_text: "Sabah 38 dakikalık boşluk temponu düşürmüş; önümüzdeki bir saati kesintisiz arama bloğuna ayırırsan farkı hızla kapatırsın.",
    text: "",
    status: "bekliyor",
    decided_by: null,
    sent_at: null,
    failure: null,
    shadow: null,
  },
  {
    id: 1,
    rep_id: "r4",
    rep_name: REPS[3][1],
    created_at: new Date(Date.now() - 70 * 60000).toISOString(),
    body: `🧭 Pusula · 10:08
${REPS[3][1].split(" ")[0]}, bugün şu başlıklarda temponun gerisindesin:
- Ulaşılan: 2; bu saate kadar 5 bekleniyordu (günlük ortalaman 24)`,
    ai_text: null,
    text: "",
    status: "gonderildi",
    decided_by: null,
    sent_at: new Date(Date.now() - 70 * 60000).toISOString(),
    failure: null,
    shadow: true,
  },
];
for (const n of NUDGES) n.text = n.ai_text ? `${n.body}\n💡 ${n.ai_text}` : n.body;


const ME: Me = {
  email: "yusuf.aras@rexven.com",
  role: "admin",
  rep_id: null,
  full_name: "Yusuf Aras",
  finance: true,
};

// Kullanıcılar ve yetkiler: uydurma ekip (gerçek kişi yok).
const SALES_KEYS = ["satis/genel", "satis/canli", "satis/karsilastir", "satis/pano", "satis/raporlar", "satis/gorusmeler", "satis/ceo",
  "satis/elde-tutma", "satis/elde-gorusmeler", "satis/satican", "satis/satican-gorus", "satis/reco-prim", "satis/mentor-canli", "satis/mentor-prim", "satis/mentor-kpi", "satis/katalog"];
const FIN_KEYS = ["genel", "seyir", "uyarilar", "gelir", "akis", "karlilik", "projeksiyon", "bilanco", "vergi", "personel", "hesaplar"].map((t) => `finans/${t}`);
const userRow = (email: string, full_name: string, category: string, role: "rep" | "admin", perms: string[] | null, effective: string[], extra = {}) => ({
  email, rep_id: email, full_name, category, role, perms, effective, active: true, ana: false,
  kaynak: "panel", updated_at: "2026-11-20T09:12:00+03:00", must_change: false, ...extra,
});
const USERS = {
  users: [
    userRow(ME.email, "Yusuf Aras", "management", "admin", ["*"], [...SALES_KEYS, ...FIN_KEYS, "kullanicilar"], { ana: true, kaynak: "vercel", updated_at: null }),
    userRow("deniz.ornek@rexven.com", "Deniz Örnek", "management", "admin", ["*"], [...SALES_KEYS, ...FIN_KEYS, "kullanicilar"]),
    userRow("ece.muhasebe@rexven.com", "Ece Muhasebe", "other", "admin", FIN_KEYS.filter((k) => k !== "finans/personel"), FIN_KEYS.filter((k) => k !== "finans/personel"), { must_change: true }),
    userRow("kaan.lider@rexven.com", "Kaan Lider", "sales", "admin", null, [...SALES_KEYS, "kullanicilar"]),
    ...REPS.slice(0, 4).map(([rep_id, full_name]) => ({ ...userRow(`${rep_id}@rexven.com`, full_name, "sales", "rep", null, SALES_KEYS.slice(0, 5)), rep_id })),
    { ...userRow("eski.kisi@rexven.com", "Eski Kişi", "consultancy", "admin", null, []), active: false, kaynak: null },
  ],
  candidates: [
    { email: "mert.mentor@rexven.com", full_name: "Mert Mentor", category: "consultancy" },
    { email: "selin.destek@rexven.com", full_name: "Selin Destek", category: "other" },
  ],
};

// Satış genel bakışı: 26 hafta, edinme + Re-Co cirosu ve gelen lead.
function overviewWeeks(n: number) {
  const now = new Date("2026-12-05T00:00:00Z");
  const monday = new Date(now.getTime() - ((now.getUTCDay() + 6) % 7) * 86400000);
  return Array.from({ length: n }, (_, i) => {
    const bas = new Date(monday.getTime() - (n - 1 - i) * 7 * 86400000);
    const lead = Math.round(520 + 140 * Math.sin(i / 2.6) + i * 6);
    const edinme = Math.round((lead * 2100 + 90000 * Math.cos(i / 3)) / 1000) * 1000;
    const elde = Math.round((180000 + 60000 * Math.sin(i / 4)) / 1000) * 1000;
    const run = i === n - 1;
    const k = run ? 0.7 : 1;
    return {
      bas: bas.toISOString().slice(0, 10),
      bit: new Date(bas.getTime() + 6 * 86400000).toISOString().slice(0, 10),
      lead: Math.round(lead * k), satis: Math.round((edinme * k) / 26000), yenileme: Math.round((elde * k) / 30000),
      edinme: edinme * k, elde: elde * k, ciro: (edinme + elde) * k, suruyor: run,
    };
  });
}

export function mockApi(method: string, url: string): unknown {
  const path = url.split("?")[0];
  if (path === "/api/me") return { ...ME, perms: [...SALES_KEYS, ...FIN_KEYS, "kullanicilar"] };
  if (path === "/api/satican-arama")
    return {
      acik: false,
      sayilar: { bekliyor: 12, arandi: 4, ulasilamadi: 2 },
      liste: Array.from({ length: 6 }, (_, i) => ({
        id: i + 1, telefon: `90532000000${i}`, ad: `Aday ${i + 1}`, kaynak: i % 2 ? "etiket" : "kural", etiket: i % 2 ? "Etsy eğitimi" : null,
        durum: (["bekliyor", "gonderildi", "arandi", "ulasilamadi", "bekliyor", "hata"] as const)[i],
        planlanan: i === 1 ? "2026-12-27T06:30:00Z" : null, conversation_id: null, hata: null, created_at: "2026-12-26T19:10:00Z",
      })),
    };
  if (path === "/api/mentor-prim") {
    // Uydurma mentorlar: 15 günde Rexven 66.000 ürün (Kasım 2027 Orta 209.000), mentorlar 34.000.
    const team = { toplam: 66000, tahmin: 132000, hedef: { kotu: 163000, orta: 209000, iyi: 267000 }, adlar: ["Çok kötü", "Kötü", "Orta", "İyi"], esikler: [163000, 209000, 267000], kademe: 0, oran: 0.01, tahmin_kademe: 0,
      tahmin_oran: 0.02, sonraki: { ad: "Orta", esik: 209000, oran: 0.03, kalan: 143000, gunluk_gereken: 9533 }, mentor_urun: 34000, havuz: 680, tahmin_havuz: 1360 };
    const rows: [string, number, number][] = [["Mert Mentor Uzunsoyadlı", 330, 10500], ["Selin Yol", 350, 8200], ["Can Rehber", 190, 6400],
      ["Ada Koç", 260, 5900], ["Ege Usta", 66, 1800], ["Nil Destek", 72, 1200]];
    return {
      month: "2027-11-01", available: true, veri_sonu: "2027-11-15", kapandi: false, gecen_gun: 15, ay_gunu: 30, oranlar: [0.01, 0.02, 0.03, 0.04],
      team,
      mentors: rows.map(([name, magaza, urun], i) => ({
        rep_id: `m${i}`, name, magaza, urun, pay: Math.round((urun / 34000) * 1000) / 10, prim: urun * 0.01,
        tahmin_urun: urun * 2, tahmin_prim: urun * 2 * 0.01, olursa: [urun * 2 * 0.01, urun * 2 * 0.02, urun * 2 * 0.03, urun * 2 * 0.04],
      })),
      gunler: Array.from({ length: 14 }, (_, d) => ({
        day: `2027-11-${String(15 - d).padStart(2, "0")}`, rexven: 4300 + d * 37,
        mentorlar: Object.fromEntries(rows.map(([name, , urun]) => [name, Math.round(urun / 15)])),
      })),
    };
  }
  if (path === "/api/mentor-canli/cliq") return { kanal: "mentors", metin: "**Mentor canlı · 16 Kasım 14:00** · Rexven bu ay 67.800 ürün." };
  if (path === "/api/mentor-canli") {
    const base = mockApi("GET", "/api/mentor-prim") as { mentors: { name: string; urun: number }[] } & Record<string, unknown>;
    return {
      ...base,
      bugun: { asof: new Date(Date.now() - 20 * 60_000).toISOString(), rexven: 1800, mentorlar: Object.fromEntries(base.mentors.map((m, i) => [m.name, 300 - i * 40])) },
      dun_ayni: { asof: new Date(Date.now() - 86_400_000).toISOString(), rexven: 1640, mentorlar: Object.fromEntries(base.mentors.map((m, i) => [m.name, 280 - i * 35])) },
      canli: { toplam: 67800, hiz7: 4400, kalan: 141200, gunluk_gereken: 9413, hedef_ad: "Orta", yetisir: false, bugun_dahil: true },
      gecen_ay: { ay: "2027-10-01", rexven: 61000, degisim: 8.2 },
      yukselen: base.mentors[1].name,
      mentors: base.mentors.map((m, i) => ({
        ...m, dun: Math.round(m.urun / 15), son7: Math.round((m.urun / 15) * 7), onceki7: Math.round((m.urun / 15) * 6.4), degisim7: [9.4, 18.2, -4.1, 2.5, -12, 0][i],
        egri: Array.from({ length: 14 }, (_, d) => Math.round((m.urun / 15) * (0.8 + ((d * 7 + i) % 5) / 10))),
        bugun: 300 - i * 40, dun_ayni: 280 - i * 35, gecen_ay: Math.round(m.urun * 0.92), gecen_ay_degisim: [8.7, 12, -3, 1.5, -9, 4][i],
      })),
    };
  }
  if (path === "/api/mentor-kpi") {
    const store = (i: number, paket: string, siparis: number | null, eski = "Premium") => ({
      store_id: `s${i}`, name: `Örnek Mağaza Uzun Adlı Satıcı ${i}`, paket, eski_paket: eski, siparis, abonelik_bit: "2027-06-03" });
    const mentors = ["Mert Mentor", "Selin Yol", "Can Rehber", "Ada Koç", "Ege Usta", "Nil Destek"].map((name, i) => ({
      rep_id: `m${i}`, name, magaza: 330 - i * 40, ucretli: 270 - i * 35, baslangic_ucretli: 275 - i * 35, siparis: 22000 - i * 3000,
      siparissiz: 40 - i * 4, yukselen: 3, esik_alti_sayi: 90 - i * 10, dusen_sayi: 7 - i, urun: 10500 - i * 1500,
      urun_magaza: 31.8, esik_alti: [store(1, "Premium", 0), store(2, "Elite", 12)], dusen: [store(3, "Freemium", 4)],
      churn: { vadesi_dolan: 20 - i * 3, yeniledi: 14 - i * 2, kaybedildi: 6 - i, ucretsiz: 5 - i, tamamen: 1, churn: [30, 35, 28.6, 45.5, 50, 25][i], tam_churn: 5, yaklasan: 12 - i },
      trend: ["2026-12-14", "2026-12-21", "2026-12-28"].map((day, w) => ({ day, ucretli: 270 - i * 35 + (i % 2 ? -w * 3 : w * 2) })),
    }));
    return {
      available: true, baslangic: "2026-12-09", bitis: "2026-12-28", gun: 19, esik: 30, esik_donem: 20.4, esikler: [0, 30, 100], urun_ayi: "2026-12-01",
      ekip: { magaza: 1410, ucretli: 1095, esik_alti: 390, siparissiz: 160, dusen: 27, yukselen: 18, urun: 47000,
        churn: { vadesi_dolan: 84, yeniledi: 57, kaybedildi: 27, ucretsiz: 22, tamamen: 5, churn: 32.1, tam_churn: 6, yaklasan: 41 },
        mentorsuz_churn: { vadesi_dolan: 60, yeniledi: 14, kaybedildi: 46, ucretsiz: 1, tamamen: 45, churn: 76.7, tam_churn: 75, yaklasan: 9 } },
      churn_donem: { bas: "2026-10-01", bit: "2026-11-01" }, mentors,
    };
  }
  if (path === "/api/mentor-verim") {
    const stats = (i: number) => ({
      ucretli: 232 - i * 35, olculen: 159 - i * 25, olculemeyen: 65 - i * 10, aktif: 99 - i * 15, aktif_oran: [62.3, 64.3, 56, 67.6, 38.7, 54.5][i],
      urun: 22800 - i * 3000, urun_musteri: 143.6, gorusme: 99 - i * 10, gelmedi: 20 - i * 2, gorusme_saat: 67.3 - i * 8, gorusme_musteri: 0.43,
      mail_giden: 830 - i * 100, mail_gelen: 1222 - i * 150, mail_saat: 61.9 - i * 7, mail_musteri: 8.84, toplam_saat: 129.2 - i * 15,
      dk_musteri: 33.4, kapsanan: 120 - i * 18, kapsama: 51.7,
      ilk_gorusme: { devir: 30 - i * 3, bekleyen: 4, geciken: i % 2, adet: 26 - i * 3, ortanca: 2.4, ortalama: 3.9, bir_gun: 8, uc_gun: 17, yedi_gun: 23 },
    });
    const mentors = ["Mert Mentor", "Selin Yol", "Can Rehber", "Ada Koç", "Ege Usta", "Nil Destek"].map((name, i) => ({ rep_id: `m${i}`, name, ...stats(i) }));
    return {
      available: true, esik: 30, esikler: [1, 10, 30, 100], gun: 28, baslangic: "2026-12-01", bitis: "2026-12-29", urun_gunu: "2026-12-28",
      temas_senkron: "2026-12-29T09:10:00+03:00", mail_dk: { giden: 3, gelen: 1 },
      ekip: { ...stats(0), ucretli: 803, olculen: 512, olculemeyen: 175, aktif: 311, aktif_oran: 60.7, kapsanan: 410, kapsama: 51.1 }, mentors,
      devir_gun: 90,
      onboarding: { satis: 209, adet: 194, ortanca: 0.9, ortalama: 1.1, bir_gun: 120, uc_gun: 170, yedi_gun: 190, bekleyen: 15,
        aylik: [{ ay: "2026-10", adet: 78, ortanca: 0.8 }, { ay: "2026-11", adet: 51, ortanca: 0.9 }, { ay: "2026-12", adet: 65, ortanca: 1 }],
        bekleyen_durum: [{ durum: "Şirket&Banka Açılışında", adet: 9, en_eski_gun: 61 }, { durum: "Onboarding", adet: 6, en_eski_gun: 3 }] },
    };
  }
  if (path === "/api/katalog") {
    const team = { toplam: 66000, tahmin: 132000, hedef: { kotu: 163000, orta: 209000, iyi: 267000 }, adlar: ["Çok kötü", "Kötü", "Orta", "İyi"], esikler: [163000, 209000, 267000], kademe: 0, oran: 0.0035, tahmin_kademe: 0,
      tahmin_oran: 0.007, sonraki: { ad: "Orta", esik: 209000, oran: 0.01, kalan: 143000, gunluk_gereken: 9533 } };
    return {
      month: "2027-11-01", kisi: "Örnek İş Geliştirme Sorumlusu", unvan: "İş geliştirme", available: true, veri_sonu: "2027-11-15", kapandi: false,
      gecen_gun: 15, ay_gunu: 30, oranlar: [0.0035, 0.007, 0.01, 0.013], yeni_oran: 0.09, team,
      parca1: { prim: 230, tahmin_prim: 460, olursa: [460, 919, 1313, 1707] }, parca2: { urun: 340, prim: 34, tahmin_prim: 68 }, prim: 264, tahmin_prim: 528,
      urunler: { cesit: 412, top: Array.from({ length: 15 }, (_, i) => ({ product_id: i, name: `Örnek Ürün Adı Uzun Bir Tişört Modeli ${i}`, urun: 9000 - i * 500 })),
        tum: Array.from({ length: 40 }, (_, i) => ({ product_id: i, name: `Örnek Ürün Adı Uzun Bir Tişört Modeli ${i}`, urun: 9000 - i * 200 })) },
      yeni: [
        { product_id: 901, name: "Örnek Yeni Kupa Modeli", ilk_gun: "2027-03-04", durum: "onayli", tur: "tip", notes: null, bu_ay: 340, sayilir: true, bitis: "2028-03-01" },
        { product_id: 902, name: "Örnek Aday Ürün Almanya Baskı", ilk_gun: "2027-11-09", durum: "aday", tur: null, notes: null, bu_ay: 25, sayilir: false, bitis: "2028-11-01" },
      ],
      trend: ["2027-06", "2027-07", "2027-08", "2027-09", "2027-10", "2027-11"].map((m, i) => ({ month: `${m}-01`, urun: 110000 + i * 9000, cesit: 380 + i * 6 })),
      canli: { bugun: 1800, asof: new Date(Date.now() - 20 * 60_000).toISOString(), dun_ayni: 1640, dun: 4300, toplam: 67800, kalan: 141200, gunluk_gereken: 9413,
        hiz7: 4400, hedef_ad: "Orta", yetisir: false, bugun_dahil: true, gecen_ay: { ay: "2027-10-01", rexven: 61000, degisim: 8.2 },
        egri: Array.from({ length: 14 }, (_, d) => 3900 + ((d * 37) % 600)) },
      karar_verebilir: true,
    };
  }
  if (path === "/api/reco-prim") {
    const team = { toplam: 290000, tahmin: 580000, hedef: { kotu: 0, orta: 574000, iyi: 622000 }, adlar: ["Kötü", "Orta", "İyi"], esikler: [574000, 622000], kademe: 0, oran: 0.025, tahmin_kademe: 1,
      tahmin_oran: 0.035, sonraki: { ad: "İyi", esik: 622000, oran: 0.045, kalan: 332000, gunluk_gereken: 22133 } };
    return { month: "2027-11-01", kisi: "Örnek Re-Co Sorumlusu", unvan: "Re-Co (yenileme)", kapandi: false, gecen_gun: 15, ay_gunu: 30,
      oranlar: [0.025, 0.035, 0.045], adet: 16, team, prim: 7250, tahmin_prim: 20300, olursa: [14500, 20300, 26100] };
  }
  if (path === "/api/satican-arama/ekip")
    return {
      ekip: [
        { eposta: "deniz@ornek.com", ad: "Deniz Yıldız", birim: "Satış & Onboarding", hitap: "Bey", telefon: "905320000001", lead_id: "1", son_arama: "2026-12-28T10:00:00Z" },
        { eposta: "ece@ornek.com", ad: "Ece Kaya", birim: "Destek", hitap: "Hanım", telefon: null, lead_id: null, son_arama: null },
      ],
    };
  if (path === "/api/satican-arama/secenekler")
    return {
      durumlar: [{ ad: "Düşünmek İstiyor", sayi: 2004 }, { ad: "1.Arama-Ulaşılamadı", sayi: 522 }, { ad: "Satış Fırsatı", sayi: 340 }],
      etiketler: ["Etsy eğitimi", "Amazon Eğitimi", "Kamp formu"],
    };
  if (path === "/api/satican-gorus/calls" || path === "/api/satican/agent/calls")
    return {
      iyi: 1, orta: 2,
      calls: [
        { id: "conv_ornek1", yon: "gelen", kim: "yusuf.aras@rexven.com", model: "claude-sonnet-5-5", baslangic: 1797932400, sure_sn: 835,
          cevaplar: [1.23, 1.83, 1.91, 1.53, 1.53, 1.48, 1.41, 1.48, 3.33, 1.67, 2.19, 1.41, 1.38, 1.56, 1.59], medyan: 1.56, en_uzun: 3.33,
          hizli_oran: 0, maliyet_usd: 1.42, puanlanir: true, oturum: 32, sonar: 2.8, ders: 10 },
        { id: "conv_ornek2", yon: "giden", kim: null, model: "claude-sonnet-5-5", baslangic: 1797928800, sure_sn: 100,
          cevaplar: [1.5, 1, 1.1, 1.3, 1.3, 1.1], medyan: 1.3, en_uzun: 1.5, hizli_oran: 0, maliyet_usd: 0.18,
          puanlanir: false, oturum: null, sonar: null, ders: null },
      ],
    };
  if (path === "/api/users" && method === "GET") return USERS;
  if (path === "/api/usage") return { gun: 7, olcum_basi: "2026-11-01T00:00:00+03:00", kisiler: [] };
  if (path === "/api/users" || path === "/api/users/password")
    return { email: "mert.mentor@rexven.com", full_name: "Mert Mentor", password: "abcd-efgh-jk" };
  if (path.startsWith("/api/users/")) return { ok: "true" };
  if (path.startsWith("/api/finance/")) return mockFinance(method, url);
  if (path === "/api/okr") return mockOkr();
  if (path.startsWith("/api/okr/")) return { ok: true, id: 1 };
  if (path === "/api/live") return live();
  if (path === "/api/leaves" && method === "POST") {
    LEAVES.has("r5") ? LEAVES.delete("r5") : LEAVES.add("r5");
    return { ok: true };
  }
  if (path === "/api/excused" && method === "POST") {
    const d = new Date();
    d.setHours(10, 0, 0, 0);
    EXCUSED.push({ id: EXCUSED.length + 1, rep_id: "r2", start: d.toISOString(), end: new Date(d.getTime() + 3600000).toISOString(), reason: "Eğitim" });
    return { id: EXCUSED.length };
  }
  if (path.startsWith("/api/excused/") && method === "DELETE") {
    EXCUSED.splice(0, EXCUSED.length);
    return { ok: true };
  }
  if (path === "/api/sales-report") return mockReport();
  if (path === "/api/ciro-lead" || path === "/api/sales-overview") {
    const span = new URLSearchParams(url.split("?")[1] ?? "").get("span") ?? "6";
    const n = span === "3" ? 13 : span === "12" ? 36 : span === "yil" ? 36 : 26;
    const seri = overviewWeeks(n);
    if (path === "/api/ciro-lead")
      return { available: true, span, lead_basi_ciro: 2140, seri: seri.map(({ bas, bit, lead, satis, edinme, suruyor }) => ({ bas, bit, lead, satis, edinme, suruyor })) };
    const sum = (k: "ciro" | "edinme" | "elde" | "lead" | "satis" | "yenileme") => seri.reduce((a, r) => a + r[k], 0);
    return {
      available: true, span, bas: seri[0].bas, seri,
      toplam: { ciro: sum("ciro"), edinme: sum("edinme"), elde: sum("elde"), lead: sum("lead"), satis: sum("satis"), yenileme: sum("yenileme"), lead_basi_ciro: 2140 },
      bu_ay: {
        bas: "2026-12-01", bit: "2026-12-05", onceki_bas: "2026-11-01", onceki_bit: "2026-11-05",
        ciro: 1480000, onceki_ciro: 1390000, degisim: 6.5,
        edinme: { ciro: 1210000, onceki_ciro: 1060000, degisim: 14.2, satis: 46, onceki_satis: 41, lead: 1820, onceki_lead: 2210, degisim_lead: -17.6 },
        elde: { ciro: 270000, onceki_ciro: 330000, degisim: -18.2, yenileme: 9, onceki_yenileme: 11 },
      },
      elde: { churn: 57.8, tam_churn: 30.2, yaklasan: 188, yaklasan_gun: 60 },
      uyarilar: [
        { ton: "warning", baslik: "Gelen lead %18 azaldı", metin: "Geçen hafta 512 lead geldi, önceki hafta 624. Kanal kırılımına bak.", href: "#/raporlar", kisim: "edinme" },
        { ton: "warning", baslik: "Elde tutma cirosu %18 geride", metin: "Bu ay aynı güne kadar, geçen aya göre.", href: "#/elde-tutma", kisim: "elde", tutar: 270000 },
        { ton: "warning", baslik: "23 aboneliğin vadesi 14 gün içinde", metin: "Henüz yenilemediler; Re-Co listesinden ara.", href: "#/elde-tutma", kisim: "elde", tutar: 690000 },
        { ton: "warning", baslik: "SONAR-41 geriledi: İhtiyaç analizi", metin: "Son 4 haftada 3,1, önceki 4 haftada 3,5 (S07).", href: "#/gorusmeler", kisim: "edinme" },
      ],
      data_as_of: new Date().toISOString(),
    };
  }
  if (path === "/api/paket") {
    const g = (key: string, ad: string, tur: string, musteri: number, extra: Record<string, number> = {}) => ({
      key, ad, tur, musteri, pay: Math.round((1000 * musteri) / 1950) / 10,
      sahip: { "Nihat Kemer": Math.round(musteri * 0.4), "Burcu Özkan": Math.round(musteri * 0.4), Diğer: musteri - 2 * Math.round(musteri * 0.4) },
      satiyor: Math.round(musteri * 0.5), bitis_gecmis: 0, bitis_yakin: 0, bitis_ileri: 0, bitis_yok: musteri,
      abonelik_satisi: 0, reco: 0, cikis_30g: 0, cikis_bu_yil: 0, ...extra });
    return { available: true, toplam: 1950, aktif: 1042, pasif: 518, bos: 390, yakin_gun: 60,
      gruplar: [
        g("premium", "Premium", "aktif", 980, { bitis_gecmis: 10, bitis_yakin: 188, bitis_ileri: 753, bitis_yok: 29, abonelik_satisi: 866, reco: 302 }),
        g("plus", "Plus", "aktif", 40, { bitis_yakin: 6, bitis_ileri: 30, bitis_yok: 4, abonelik_satisi: 35 }),
        g("elite", "Elite", "aktif", 22, { bitis_yakin: 5, bitis_ileri: 16, bitis_yok: 1, abonelik_satisi: 8, reco: 6 }),
        g("free", "Free", "pasif", 98, { cikis_bu_yil: 64 }),
        g("freemium", "Freemium", "pasif", 318, { cikis_bu_yil: 21 }),
        g("inactive", "Inactive", "pasif", 40, { cikis_bu_yil: 6 }),
        g("bosaltilmis", "Premium'dan boşaltılmış", "pasif", 62, { cikis_30g: 29, cikis_bu_yil: 62, abonelik_satisi: 24 }),
        g("bos", "Paket girilmemiş", "bos", 390, { abonelik_satisi: 61 }),
      ],
      cikislar: [["2026-01-01", 5, 5, 0, 0], ["2026-02-01", 10, 2, 1, 1], ["2026-03-01", 47, 11, 0, 5], ["2026-04-01", 1, 0, 1, 4],
        ["2026-09-01", 0, 0, 0, 10], ["2026-10-01", 0, 0, 0, 22]].map(([ay, free, freemium, inactive, bosaltilmis]) => ({
        ay, free, freemium, inactive, bosaltilmis, diger: 0,
        toplam: (free as number) + (freemium as number) + (inactive as number) + (bosaltilmis as number) })) };
  }
  if (path === "/api/churn") {
    const aylar = Array.from({ length: 15 }, (_, i) => {
      const d = new Date(Date.UTC(2025, 10 + i, 1)).toISOString().slice(0, 10);
      const due = i === 11 ? 62 : i > 11 ? [129, 129, 81][i - 12] : 0;
      const ren = i === 11 ? 9 : i === 12 ? 2 : 0;
      const lost = i === 11 ? 16 : 0;
      const sat = i <= 11 ? [130, 130, 82, 51, 69, 68, 54, 82, 65, 76, 103, 50][i] : 0;
      const iade = i <= 11 ? [7, 1, 1, 5, 2, 3, 3, 0, 2, 1, 3, 0][i] : 0;
      return { ay: d, vadesi_gelen: due, yeniledi: ren, kaybedildi: lost, geri_kazanildi: i === 11 ? 2 : 0, bekliyor: due - ren - lost,
        churn: ren + lost ? Math.round((1000 * lost) / (ren + lost)) / 10 : null, iade, satis: sat, iade_orani: sat ? Math.round((1000 * iade) / sat) / 10 : null };
    });
    return { available: true, aylar, son_12_ay: { yeniledi: 9, kaybedildi: 16, geri_kazanildi: 2, churn: 64 }, bu_yil: { yeniledi: 9, kaybedildi: 16, geri_kazanildi: 2, churn: 64 }, musteri: 992,
      packages: ["Rexven-Premium", "Rexven-Plus", "Rexven-Premium-Kamp", "Re-Co-Premium"],
      yaklasan_gun: 60, kaybedilen_gun: 120,
      yaklasan: Array.from({ length: 9 }, (_, i) => ({ contact_id: `y${i}`, musteri: `Müşteri ${i + 1}`, sahip: i % 3 ? "Nihat Kemer" : null,
        paket: i % 2 ? "Rexven-Premium" : "Re-Co-Premium", son_satis: "2025-11-10", satis_sayisi: 1 + (i % 2),
        vade: new Date(Date.UTC(2026, 9, 15 + i * 6)).toISOString().slice(0, 10), kalan_gun: 1 + i * 6 })),
      kaybedilen: Array.from({ length: 5 }, (_, i) => ({ contact_id: `k${i}`, musteri: `Eski Müşteri ${i + 1}`, sahip: "Burcu Özkan",
        paket: "Rexven-Plus", son_satis: "2025-10-02", satis_sayisi: 1, vade: "2026-10-02", gecen_gun: 12 + i })) };
  }
  if (path === "/api/reco/fiyat") {
    return { fiyat: { tiers: [{ ust: 1000, indirim: 50, tutar: 12000 }, { ust: 5000, indirim: 25, tutar: 24000 }],
      markup: { freemium: 0.25, plus: 0.18, premium: 0.1 }, updated_by: "admin@example.com", updated_at: "2026-12-23T09:00:00Z" } };
  }
  if (path === "/api/reco") {
    const seg = (key: string, label: string, musteri: number, reco: number) => ({
      key, label, musteri, abonelik_bitmis: Math.round(musteri * 0.2), bitis_30: Math.round(musteri * 0.08),
      bitis_90: Math.round(musteri * 0.15), abonelik_yok: Math.round(musteri * 0.3), reco_satis: reco,
      reco_ciro: reco * 7600, medyan_son1: key === "satmiyor" ? null : 140,
    });
    return {
      available: true, owner: null, owners: [["Burcu Özkan", 610], ["Nihat Kemer", 540], ["Serkan Şahin", 40]],
      bu_ay: [{ owner: "Nihat Kemer", satis: 18, ciro: 142433 }],
      segments: [seg("satiyor_yenilememis", "Satıyor · yenilememiş", 520, 0), seg("satiyor_yenilemis", "Satıyor · yenilemiş", 180, 210), seg("satmiyor", "Satmıyor", 480, 35)],
      toplam: 1180,
      liste: Array.from({ length: 8 }, (_, i) => ({ contact_id: String(i), name: `Müşteri ${i + 1}`, owner: i % 2 ? "Nihat Kemer" : "Burcu Özkan",
        paket: "Premium", abonelik_bit: `2026-${i < 4 ? "10" : "11"}-${String(10 + i * 2).padStart(2, "0")}`, gun: i * 6 - 5, son1_satis: 300 - i * 20, toplam_satis: 800 - i * 50,
        mentor: i % 3 ? "Mentor A" : "Mentor B", teklif: i === 7 ? null : { indirim: 50, tutar: 12000 },
        avantaj: i === 5 ? null : { uretim: 236000 - i * 9000, freemium_fark: 23600 - i * 900, plus_fark: 11800 - i * 450 } })),
      liste_toplam: 520, mentor: null, mentors: [["Mentor A", 193], ["Mentor B", 149], ["Mentor C", 148], ["Mentor D", 130]], uretim_gun: 175, fiyat_var: true,
    };
  }
  if (path === "/api/commission/deals") {
    const deal = (i: number, paket: string | null, asama: string, kapanis: string, ciro: boolean, sayilan: boolean, neden: string | null) => ({
      deal_id: `d${i}`, paket, asama, tutar: 32000 + i * 1500, kapanis, olusturma: kapanis, owner_rep_id: "r1",
      musteri: `Müşteri ${i}`, guncellendi: null, ciro, sayilan, neden,
    });
    return {
      month: "2026-10-01", rep_id: "r1",
      deals: [
        deal(1, "Rexven-Premium", "Kapandı Kazanıldı", "2026-10-14", true, true, null),
        deal(2, null, "Kapandı Kazanıldı", "2026-10-13", true, false, "Paket alanı boş; ciroya girer"),
        deal(3, "Rexven-Plus", "Ödeme Bekleniyor", "2026-10-12", false, false, "Aşama: Ödeme Bekleniyor (kazanılmadı)"),
        deal(4, "Rexven-Premium", "Kapandı Kazanıldı", "2026-10-09", true, true, null),
      ],
    };
  }
  if (path === "/api/contests") {
    return {
      yarismalar: [
        {
          month: "2026-12", ad: "Aralık Düellosu", odul: "Büyük Ödül", guncellendi: "2026-12-10T09:00:00Z", guncelleyen: "kod",
          takimlar: [
            { key: "kartal", ad: "Kartallar", ikon: "🦅", slogan: "Yüksekten bakar, ilk vuran olur", renk: "altin",
              uyeler: [{ rep_id: "r1", ad: "Abdullah" }, { rep_id: "r2", ad: "Serkan" }] },
            { key: "rexven", ad: "Rexvenistler", ikon: "🚀", slogan: "Rexven ruhu, durmak yok", renk: "mor",
              uyeler: [{ rep_id: "r5", ad: "Ayşe" }, { rep_id: "r3", ad: "Miray" }, { rep_id: "r4", ad: "Beytullah" }] },
          ],
        },
      ],
      renkler: ["altin", "mor", "mavi", "yesil", "kirmizi", "turkuaz"], en_az: 2, en_fazla: 6,
      temsilciler: [
        { rep_id: "r1", full_name: "Abdullah Benli" }, { rep_id: "r2", full_name: "Serkan Şahin" }, { rep_id: "r5", full_name: "Ayşe Kar" },
        { rep_id: "r3", full_name: "Miray Aksel" }, { rep_id: "r4", full_name: "Beytullah Aras" },
      ],
    };
  }
  if (path.startsWith("/api/contests/")) return { ok: true };
  if (path === "/api/contest") {
    const cum = (daily: number[]) => daily.map((_, i) => daily.slice(0, i + 1).reduce((a, b) => a + b, 0));
    const a = cum([0, 1, 0, 1, 2, 0, 0, 1, 1]);
    const b = cum([1, 0, 1, 0, 0, 0, 1, 0, 0]);
    return {
      month: "2026-12-01", contest: { ad: "Aralık Düellosu", odul: "Büyük Ödül" }, asof: null, available: true,
      lider: "kartal", fark: 3, kazanan: null, bitti: false, kalan_is_gunu: 17.4, yetisme: 0.23, takipci: "rexven",
      el_degisti: 1, mvp: ["Abdullah"], mvp_puan: 4, ilk_gun: "2026-12-01", son_gun: "2026-12-31",
      takimlar: [
        { key: "kartal", renk: "altin", ad: "Kartallar", ikon: "🦅", slogan: "Yüksekten bakar, ilk vuran olur", puan: 6, bugun: 1, tahmin: 18.6, seri: a,
          uyeler: [{ rep_id: "r1", ad: "Abdullah", puan: 4, bugun: 1 }, { rep_id: "r2", ad: "Serkan", puan: 2, bugun: 0 }] },
        { key: "rexven", renk: "mor", ad: "Rexvenistler", ikon: "🚀", slogan: "Rexven ruhu, durmak yok", puan: 3, bugun: 0, tahmin: 9.3, seri: b,
          uyeler: [{ rep_id: "r5", ad: "Ayşe", puan: 1, bugun: 0 }, { rep_id: "r3", ad: "Miray", puan: 1, bugun: 0 }, { rep_id: "r4", ad: "Beytullah", puan: 1, bugun: 0 }] },
      ],
      akis: [
        { ad: "Abdullah", takim: "kartal", renk: "altin", ikon: "🦅", gun: "2026-12-09" },
        { ad: "Serkan", takim: "kartal", renk: "altin", ikon: "🦅", gun: "2026-12-08" },
        { ad: "Miray", takim: "rexven", renk: "mor", ikon: "🚀", gun: "2026-12-07" },
        { ad: "Abdullah", takim: "kartal", renk: "altin", ikon: "🦅", gun: "2026-12-05" },
      ],
    };
  }
  if (path === "/api/commission") {
    const rows: [string, string, number, number, number][] = [
      ["r1", "Ayşe Yılmaz", 18, 22, 812000],
      ["r2", "Mehmet Kaya", 9, 11, 360000],
      ["r3", "Zeynep Demir", 28, 31, 1105000],
      ["r4", "Can Öztürk", 31, 36, 1290000],
    ];
    const el = 10.5;
    const wd = 27;
    const rate = (n: number) => (n >= 30 ? 5 : n >= 25 ? 3 : 2.5);
    return {
      month: "2026-10-01",
      available: true,
      elapsed_workdays: el,
      month_workdays: wd,
      packages: ["Rexven-Premium", "Rexven-Plus", "Rexven-Premium-Kamp"],
      tiers: [{ esik: 0, oran: 2.5 }, { esik: 25, oran: 3 }, { esik: 30, oran: 5 }],
      reps: rows.map(([rep_id, name, n, all, ciro]) => {
        const fn = (n / el) * wd;
        const fc = (ciro / el) * wd;
        const next = n >= 30 ? null : { esik: 30, oran: 5 };
        return {
          rep_id, name, sayilan: n, toplam_satis: all, ciro, oran: rate(n), prim: (rate(n) / 100) * ciro,
          ciro_sayilan: ciro * 0.85, ciro_diger: ciro * 0.15, diger_satis: all - n,
          tahmin_sayilan: Math.round(fn * 10) / 10, tahmin_ciro: fc, tahmin_oran: rate(fn), tahmin_prim: (rate(fn) / 100) * fc,
          sonraki: next ? { ...next, kalan: next.esik - n, gunluk_gereken: (next.esik - n) / (wd - el), ek_prim: ((next.oran - rate(n)) / 100) * ciro } : null,
        };
      }),
    };
  }
  if (path === "/api/source-yield") {
    const src: [string | null, number, number, number][] = [
      ["meta", 820, 0.034, 31000], ["google", 410, 0.055, 36000], ["instagram", 260, 0.02, 30000],
      ["youtube", 140, 0.064, 41000], ["tiktok", 12, 0.0, 0], [null, 530, 0.03, 32000],
    ];
    const row = ([source, lead, conv, avg]: [string | null, number, number, number]) => {
      const dok = Math.round(lead * 0.18); const den = Math.round(lead * 0.33); const ul = lead - dok - den;
      const satan = Math.round(lead * conv); const ciro = satan * avg;
      return { source, lead, dokunulmamis: dok, ulasilamadi: den, ulasildi: ul, musteri: satan, satan_lead: satan, satis: satan, ciro,
        islenme: Math.round((1000 * (lead - dok)) / lead) / 10, ulasma: Math.round((1000 * ul) / (lead - dok)) / 10,
        satis_orani: Math.round((1000 * satan) / lead) / 10, lead_basi_ciro: Math.round(ciro / lead) };
    };
    const rows = src.map(row);
    const lead = rows.reduce((a, r) => a + r.lead, 0); const ciro = rows.reduce((a, r) => a + r.ciro, 0);
    return { dim: "utm_source", label: "Reklam kaynağı (UTM)", available: true, rows,
      total: { ...rows[0], source: null, lead, ciro, lead_basi_ciro: Math.round(ciro / lead), satis_orani: 3.4, islenme: 82, ulasma: 59.8 } };
  }
  if (path === "/api/nudges") return { items: NUDGES, approval_required: true, ai: true };
  if (path.startsWith("/api/nudges/") && method === "POST") {
    const item = NUDGES.find((n) => String(n.id) === path.split("/").pop());
    if (item) {
      item.status = "gonderildi";
      item.sent_at = new Date().toISOString();
      item.shadow = true;
    }
    return { status: "gonderildi" };
  }
  if (path === "/api/commentary" && method === "POST") {
    return {
      text: [
        "- En büyük risk Mehmet: 38 dk hareketsiz ve arama hedefin %55'inde; şimdi kısa bir görüşme iyi olur.",
        "- Ekip doluluğu %66 ile hedefin (%70) biraz altında; kayıp zaman öğle sonrasında toplanıyor.",
        "- Ayşe arama ve toplantıda hedefin üstünde; bugünkü temposu ekibin en iyisi.",
        "- 3 toplantının sonucu girilmemiş; saat 14:00'ten önce tamamlatmak raporları düzeltir.",
      ].join("\n"),
      data_as_of: new Date(Date.now() - 4 * 60000).toISOString(),
      at: new Date().toISOString(),
    };
  }
  if (path === "/api/reps") return REPS.map(([rep_id, full_name]) => ({ rep_id, full_name }));
  if (path === "/api/compare") {
    const q = new URLSearchParams(url.split("?")[1] ?? "");
    return { now: new Date().toISOString(), a: compareSide(q, "a"), b: compareSide(q, "b") };
  }
  if (path === "/api/login" && method === "POST") return { email: ME.email, role: ME.role };
  if (path === "/api/logout") return { ok: "true" };
  if (path === "/api/ingest" && method === "POST") {
    return {
      seconds: 14.2,
      steps: {
        aramalar: { fetched: 9, inserted: 7, failed: 0 },
        whatsapp: { fetched: 3, inserted: 2, failed: 0 },
        crm_islemleri: { Notes: { fetched: 4, written: 3 }, Leads: { fetched: 6, written: 5 } },
      },
    };
  }
  return undefined;
}
