// Menü ikonları: ince çizgi (Mercury tarzı), sekme adresine göre. Daraltılmış menüde yalnız ikon kalır.
const PATHS: Record<string, string[]> = {
  genel: ["M4 4h7v7H4z", "M13 4h7v7h-7z", "M4 13h7v7H4z", "M13 13h7v7h-7z"],
  canli: ["M3 12h4l3-8 4 16 3-8h4"],
  pano: ["M12 3a9 9 0 1 0 0 18 9 9 0 0 0 0-18Z", "M12 7a5 5 0 1 0 0 10 5 5 0 0 0 0-10Z", "M12 11.5v1"],
  raporlar: ["M5 20v-9", "M12 20V5", "M19 20v-6", "M3 20h18"],
  karsilastir: ["M8 4v16", "M16 4v16", "M4 9h8", "M12 15h8"],
  ceo: ["M7 3h7l5 5v13H7z", "M14 3v5h5", "M10 13h6", "M10 17h4"],
  gorusmeler: ["M5 4h3l2 5-2.5 1.5a11 11 0 0 0 6 6L15 14l5 2v3a2 2 0 0 1-2 2A16 16 0 0 1 3 6a2 2 0 0 1 2-2Z"],
  "elde-tutma": ["M4 12a8 8 0 0 1 14-5.3", "M20 12a8 8 0 0 1-14 5.3", "M18 3v4h-4", "M6 21v-4h4"],
  "elde-gorusmeler": ["M5 4h3l2 5-2.5 1.5a11 11 0 0 0 6 6L15 14l5 2v3a2 2 0 0 1-2 2A16 16 0 0 1 3 6a2 2 0 0 1 2-2Z"],
  "mentor-prim": ["M12 3a9 9 0 1 0 0 18 9 9 0 0 0 0-18Z", "M15 8.5c-.6-.9-1.7-1.5-3-1.5-1.7 0-3 .9-3 2.2 0 3 6 1.6 6 4.6 0 1.3-1.3 2.2-3 2.2-1.3 0-2.4-.6-3-1.5", "M12 5.5V7", "M12 17v1.5"],
  "reco-prim": ["M12 3a9 9 0 1 0 0 18 9 9 0 0 0 0-18Z", "M15 8.5c-.6-.9-1.7-1.5-3-1.5-1.7 0-3 .9-3 2.2 0 3 6 1.6 6 4.6 0 1.3-1.3 2.2-3 2.2-1.3 0-2.4-.6-3-1.5", "M12 5.5V7", "M12 17v1.5"],
  "mentor-canli": ["M3 12h4l3-8 4 16 3-8h4"],
  "mentor-kpi": ["M12 3a9 9 0 1 0 0 18 9 9 0 0 0 0-18Z", "M12 7a5 5 0 1 0 0 10 5 5 0 0 0 0-10Z", "M12 11.5v1"],
  katalog: ["M4 7l8-4 8 4-8 4z", "M4 7v10l8 4 8-4V7", "M12 11v10"],
  satican: ["M6 8h12v11H6z", "M12 4v4", "M10 13h.01", "M14 13h.01", "M10 16h4", "M3 12v3", "M21 12v3"],
  "satican-arama": ["M5 4h3l2 5-2.5 1.5a11 11 0 0 0 6 6L15 14l5 2v3a2 2 0 0 1-2 2A16 16 0 0 1 3 6a2 2 0 0 1 2-2Z", "M15 3h6v6", "m21 3-6 6"],
  "satican-gorus": ["M4 14v-2a8 8 0 0 1 16 0v2", "M4 14h3v6H5a1 1 0 0 1-1-1z", "M20 14h-3v6h2a1 1 0 0 0 1-1z"],
  "finans/genel": ["M4 4h7v7H4z", "M13 4h7v7h-7z", "M4 13h7v7H4z", "M13 13h7v7h-7z"],
  "finans/seyir": ["M6 3h11a2 2 0 0 1 2 2v16H8a2 2 0 0 1-2-2z", "M6 19a2 2 0 0 1 2-2h11", "m10 8 1.5 1.5L15 6", "M10 13h5"],
  "finans/uyarilar": ["M6 16V11a6 6 0 0 1 12 0v5l2 2H4z", "M10 21h4"],
  "finans/gelir": ["M3 17l6-6 4 4 8-8", "M15 7h6v6"],
  "finans/akis": ["M4 8h14l-3-3", "M20 16H6l3 3"],
  "finans/projeksiyon": ["M4 6h16v14H4z", "M4 10h16", "M9 3v5", "M15 3v5"],
  "finans/karlilik": ["M19 5 5 19", "M7 5a2 2 0 1 0 0 4 2 2 0 0 0 0-4Z", "M17 15a2 2 0 1 0 0 4 2 2 0 0 0 0-4Z"],
  "finans/bilanco": ["M12 4v16", "M6 20h12", "M4 8h16", "M6 8l-3 6h6z", "M18 8l-3 6h6z"],
  "finans/vergi": ["M7 3h7l5 5v13H7z", "M14 3v5h5", "M10 13h6", "M10 17h6"],
  "finans/personel": ["M12 4a4 4 0 1 0 0 8 4 4 0 0 0 0-8Z", "M4 21a8 8 0 0 1 16 0"],
  "finans/hesaplar": ["m3 10 9-6 9 6", "M5 10v8", "M10 10v8", "M14 10v8", "M19 10v8", "M3 21h18"],
  kullanicilar: ["M9 4a4 4 0 1 0 0 8 4 4 0 0 0 0-8Z", "M2 21a7 7 0 0 1 14 0", "M16 4.5a4 4 0 0 1 0 7", "M18 14.5a7 7 0 0 1 4 6.5"],
  destek: ["M4 5h16v11H9l-5 4z"],
  gozcu: ["M2 12s3.5-7 10-7 10 7 10 7-3.5 7-10 7S2 12 2 12Z", "M12 9a3 3 0 1 0 0 6 3 3 0 0 0 0-6Z"],
  acik: ["M12 8a4 4 0 1 0 0 8 4 4 0 0 0 0-8Z", "M12 2v2", "M12 20v2", "m4.9 4.9 1.4 1.4", "m17.7 17.7 1.4 1.4", "M2 12h2", "M20 12h2", "m4.9 19.1 1.4-1.4", "m17.7 6.3 1.4-1.4"],
  koyu: ["M20 14.5A8 8 0 0 1 9.5 4 8 8 0 1 0 20 14.5Z"],
};

export function NavIcon({ name }: { name: string }) {
  const paths = PATHS[name];
  if (!paths) return null;
  return (
    <svg className="nav-ico" width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.7" strokeLinecap="round" strokeLinejoin="round" aria-hidden>
      {paths.map((d) => (
        <path key={d} d={d} />
      ))}
    </svg>
  );
}
