-- Pusula veritabanı şeması.
-- Tüm timestamp'ler timestamptz; uygulama katmanı org'un timezone'unu
-- (bugün Europe/Istanbul) kullanır.
--
-- org_id: çok kiracılılık BUGÜN kurulmuyor; tüm veri tablolarında
-- org_id taşınması, ileride başka satış operasyonlarının aynı şemayla
-- çalışabilmesi için. Varsayılan 'rexven'; uygulama katmanı değeri
-- pusula/config.py'den (ORG_ID) okur.
--
-- Dosya hem sıfırdan hem mevcut veritabanına uygulanabilir: CREATE'ler
-- son hâli tanımlar, sondaki geçiş blokları eski kurulumları aynı hâle
-- getirir (idempotent).

-- orgs: Pusula'yı kullanan organizasyonlar.
CREATE TABLE IF NOT EXISTS orgs (
    org_id      text PRIMARY KEY,
    name        text NOT NULL,
    timezone    text NOT NULL DEFAULT 'Europe/Istanbul',
    created_at  timestamptz DEFAULT now()
);

-- segments: org'un huni segmentleri (ör. hot_core / Sıcak Çekirdek).
-- Tanımlar koda değil veriye yazılır; seed dosyasıyla yüklenir.
CREATE TABLE IF NOT EXISTS segments (
    org_id      text NOT NULL,
    key         text NOT NULL,  -- 'hot_core'
    label       text NOT NULL,  -- 'Sıcak Çekirdek'
    sort_order  int NOT NULL,
    PRIMARY KEY (org_id, key)
);

-- bug_codes: davranışsal hata kodu kataloğu (ROADMAP'teki 0x kodları).
-- description LLM'e verilecek tanımdır; kodlar koda gömülmez.
CREATE TABLE IF NOT EXISTS bug_codes (
    org_id       text NOT NULL,
    code         text NOT NULL,  -- '0x0001'
    scope        text NOT NULL CHECK (scope IN ('intra_call', 'cross_channel')),
    title        text NOT NULL,  -- kısa ad
    description  text NOT NULL,  -- LLM'e verilecek tanım
    active       boolean NOT NULL DEFAULT true,
    created_at   timestamptz DEFAULT now(),
    PRIMARY KEY (org_id, code)
);

-- events: tüm kanallardan gelen ham olay kayıtları.
-- (org_id, channel, source_ref) tekilliği ile aynı kaynak kaydın iki
-- kez yazılması engellenir (idempotent ingest).
CREATE TABLE IF NOT EXISTS events (
    id            bigserial PRIMARY KEY,
    org_id        text NOT NULL DEFAULT 'rexven',
    thread_id     text,
    channel       text CHECK (channel IN ('call', 'email', 'whatsapp', 'meeting', 'note', 'task')),
    direction     text CHECK (direction IN ('inbound', 'outbound', 'internal')),
    rep_id        text,
    occurred_at   timestamptz,
    source_ref    text,
    body          text,
    body_quality  text CHECK (body_quality IN ('low', 'medium', 'high')),
    meta          jsonb,
    created_at    timestamptz DEFAULT now(),
    UNIQUE (org_id, channel, source_ref)
);

-- threads: müşteri/aday bazında konuşma zinciri özeti ve durumu.
-- segment, org'un segments tablosundaki bir key'e referans verir.
CREATE TABLE IF NOT EXISTS threads (
    org_id                  text NOT NULL DEFAULT 'rexven',
    thread_id               text NOT NULL,
    segment                 text,
    owner_rep_id            text,
    first_touch_at          timestamptz,
    last_touch_at           timestamptz,
    touch_count_by_channel  jsonb,
    state                   jsonb,
    created_at              timestamptz DEFAULT now(),
    PRIMARY KEY (org_id, thread_id),
    FOREIGN KEY (org_id, segment) REFERENCES segments (org_id, key)
);

-- commitments: konuşmalardan çıkarılan taahhütler ve akıbetleri.
-- quote: taahhüdün kaynaktaki kanıt alıntısı.
CREATE TABLE IF NOT EXISTS commitments (
    id                  bigserial PRIMARY KEY,
    org_id              text NOT NULL DEFAULT 'rexven',
    thread_id           text,
    source_event_id     bigint REFERENCES events (id),
    text                text,
    quote               text,
    due_at              timestamptz,
    fulfilled_event_id  bigint REFERENCES events (id),
    status              text CHECK (status IN ('open', 'fulfilled', 'broken', 'expired')),
    created_at          timestamptz DEFAULT now()
);

-- sync_state: org + kaynak bazında senkronizasyon imleci.
CREATE TABLE IF NOT EXISTS sync_state (
    org_id          text NOT NULL DEFAULT 'rexven',
    source_name     text NOT NULL,
    last_synced_at  timestamptz,
    last_cursor     text,
    updated_at      timestamptz,
    PRIMARY KEY (org_id, source_name)
);

CREATE INDEX IF NOT EXISTS idx_events_thread_occurred ON events (thread_id, occurred_at);
CREATE INDEX IF NOT EXISTS idx_events_rep_occurred ON events (rep_id, occurred_at);
CREATE INDEX IF NOT EXISTS idx_commitments_status_due ON commitments (status, due_at);

-- identities: kalıcı thread kimliği ile dış kimlikler arasındaki eşleme.
-- Zoho lead -> contact dönüşümünde ID değişse de hat kopmaz; aynı telefon,
-- e-posta veya Zoho ID'si her zaman aynı org içindeki aynı thread'e çözülür.
CREATE TABLE IF NOT EXISTS identities (
    id             bigserial PRIMARY KEY,
    org_id         text NOT NULL DEFAULT 'rexven',
    thread_id      text NOT NULL,
    id_type        text NOT NULL,  -- zoho_lead | zoho_contact | phone | email
    id_value       text NOT NULL,  -- normalize edilmiş hali
    first_seen_at  timestamptz DEFAULT now(),
    last_seen_at   timestamptz DEFAULT now(),
    UNIQUE (org_id, id_type, id_value),
    FOREIGN KEY (org_id, thread_id) REFERENCES threads (org_id, thread_id)
);

-- thread_merges: iki hattın birleştirilme kaydı (denetim izi).
CREATE TABLE IF NOT EXISTS thread_merges (
    id                bigserial PRIMARY KEY,
    org_id            text NOT NULL DEFAULT 'rexven',
    winner_thread_id  text NOT NULL,
    loser_thread_id   text NOT NULL,
    reason            text,  -- hangi kimlik eşleşmesi tetikledi
    merged_at         timestamptz DEFAULT now()
);

-- blocked_identifiers: kimlik çözümlemede tamamen yok sayılacak
-- tanımlayıcılar (ör. santral numarası, ortak ofis e-postası).
CREATE TABLE IF NOT EXISTS blocked_identifiers (
    org_id    text NOT NULL DEFAULT 'rexven',
    id_type   text NOT NULL,
    id_value  text NOT NULL,
    note      text,
    PRIMARY KEY (org_id, id_type, id_value)
);

-- blocked_domains: e-posta kimliklerinde tamamen yok sayılacak
-- domainler (ör. şirket içi adresler). Sadece e-posta için geçerlidir;
-- telefonda domain kontrolü yoktur.
CREATE TABLE IF NOT EXISTS blocked_domains (
    org_id      text NOT NULL DEFAULT 'rexven',
    domain      text NOT NULL,  -- küçük harf, @ olmadan: "rexven.com"
    note        text,
    created_at  timestamptz DEFAULT now(),
    PRIMARY KEY (org_id, domain)
);

CREATE INDEX IF NOT EXISTS idx_identities_thread ON identities (thread_id);

-- leads: Zoho Leads özeti (48s / 3 arama penceresi için).
-- assigned_at = Created_Time; Zoho metadata'da ayrı Owner atama alanı yok.
-- status = Zoho Lead_Status (salt okunur; Pusula yazmaz).
-- pusula_state = yerel durum otomasyonu (Zoho'ya yazılmaz).
CREATE TABLE IF NOT EXISTS leads (
    org_id            text NOT NULL DEFAULT 'rexven',
    lead_id           text NOT NULL,
    thread_id         text,
    status            text,
    owner_rep_id      text,
    assigned_at       timestamptz,
    source            text,
    full_name         text,  -- Zoho Full_Name; identities'e yazılmaz
    pusula_state      text
        CHECK (pusula_state IS NULL OR pusula_state IN (
            'active', 'stale', 'aging', 'archived', 'nurture', 'closed'
        )),
    pusula_state_at   timestamptz,
    status_changed_at timestamptz,
    status_changed_source text
        CHECK (status_changed_source IS NULL OR status_changed_source IN (
            'gercek', 'tahmini'
        )),
    created_at        timestamptz DEFAULT now(),
    PRIMARY KEY (org_id, lead_id),
    FOREIGN KEY (org_id, thread_id) REFERENCES threads (org_id, thread_id)
);

CREATE INDEX IF NOT EXISTS idx_leads_thread ON leads (org_id, thread_id);
CREATE INDEX IF NOT EXISTS idx_leads_assigned_at ON leads (org_id, assigned_at);
CREATE INDEX IF NOT EXISTS idx_leads_pusula_state
    ON leads (org_id, pusula_state, owner_rep_id);
CREATE INDEX IF NOT EXISTS idx_leads_karar_bekleyen
    ON leads (org_id, owner_rep_id, status_changed_at)
    WHERE status = 'Düşünmek İstiyor';

-- contacts: Zoho Contacts (Deal → Contact → Lead zinciri için).
-- lead_id Zoho'da doğrudan yok; thread üzerindeki zoho_lead kimliğinden çözülür.
CREATE TABLE IF NOT EXISTS contacts (
    org_id         text NOT NULL DEFAULT 'rexven',
    contact_id     text NOT NULL,
    lead_id        text,
    thread_id      text,
    created_at     timestamptz,
    owner_rep_id   text,
    full_name      text,  -- Zoho Full_Name; identities'e yazılmaz
    PRIMARY KEY (org_id, contact_id),
    FOREIGN KEY (org_id, thread_id) REFERENCES threads (org_id, thread_id)
);

CREATE INDEX IF NOT EXISTS idx_contacts_thread ON contacts (org_id, thread_id);
CREATE INDEX IF NOT EXISTS idx_contacts_lead ON contacts (org_id, lead_id);

-- deals: Zoho Deals (satış). cycle_start_at = bağlı lead'in Zoho Created_Time
-- (leads.assigned_at). Nisan 2026 toplu taşıma lead'lerinde
-- cycle_start_reliable = false.
CREATE TABLE IF NOT EXISTS deals (
    org_id                 text NOT NULL DEFAULT 'rexven',
    deal_id                text NOT NULL,
    contact_id             text,
    lead_id                text,
    thread_id              text,
    stage                  text,
    amount                 numeric,
    created_at             timestamptz,
    closed_at              timestamptz,
    owner_rep_id           text,
    source                 text,
    cycle_start_at         timestamptz,
    cycle_start_reliable   boolean,
    PRIMARY KEY (org_id, deal_id),
    FOREIGN KEY (org_id, thread_id) REFERENCES threads (org_id, thread_id)
);

CREATE INDEX IF NOT EXISTS idx_deals_owner_created
    ON deals (org_id, owner_rep_id, created_at);
CREATE INDEX IF NOT EXISTS idx_deals_thread ON deals (org_id, thread_id);
CREATE INDEX IF NOT EXISTS idx_deals_contact ON deals (org_id, contact_id);

-- reps: satış temsilcileri (Zoho kullanıcıları).
-- category TÜRETİLMİŞ bir alandır; her sync'te şöyle hesaplanır:
--   coalesce(category_override, role_category_map[zoho_role], 'other')
-- Kural tabanlı eşleme role_category_map'te yaşar; kişi bazında
-- istisna gerektiğinde category_override doldurulur ve haritayı ezer.
-- category_override ve active elle yönetilir, sync asla dokunmaz.
-- zoho_profile sadece referans amaçlıdır, filtre olarak kullanılmaz.
CREATE TABLE IF NOT EXISTS reps (
    org_id             text NOT NULL DEFAULT 'rexven',
    rep_id             text NOT NULL,  -- Zoho user id
    full_name          text NOT NULL,
    email              text,
    zoho_role          text,
    zoho_profile       text,
    category           text NOT NULL DEFAULT 'other'
        CHECK (category IN ('sales', 'consultancy', 'management', 'other')),
    category_override  text  -- doluysa haritayı ezer
        CHECK (category_override IN ('sales', 'consultancy', 'management', 'other')),
    active             boolean NOT NULL DEFAULT true,
    created_at         timestamptz DEFAULT now(),
    updated_at         timestamptz DEFAULT now(),
    PRIMARY KEY (org_id, rep_id)
);

-- Şema, category_override'dan önce kurulmuş veritabanlarında da
-- idempotent uygulanabilsin diye kolon ayrıca ALTER ile eklenir.
ALTER TABLE reps ADD COLUMN IF NOT EXISTS category_override text
    CHECK (category_override IN ('sales', 'consultancy', 'management', 'other'));

-- role_category_map: Zoho rol adı -> kategori eşlemesi.
-- reps.category her sync'te bu haritadan yeniden hesaplanır;
-- haritada olmayan roller 'other' sayılır ve sync uyarı basar.
CREATE TABLE IF NOT EXISTS role_category_map (
    org_id      text NOT NULL DEFAULT 'rexven',
    zoho_role   text NOT NULL,
    category    text NOT NULL
        CHECK (category IN ('sales', 'consultancy', 'management', 'other')),
    note        text,
    created_at  timestamptz DEFAULT now(),
    PRIMARY KEY (org_id, zoho_role)
);

-- 'core_telesales' -> 'sales' geçişi: değer kümesinin eski haliyle
-- kurulmuş veritabanlarında kısıtlar tazelenir ve veri taşınır.
-- Yeni kurulumda ve tekrarlanan uygulamada etkisiz (idempotent).
ALTER TABLE reps DROP CONSTRAINT IF EXISTS reps_category_check;
ALTER TABLE reps DROP CONSTRAINT IF EXISTS reps_category_override_check;
ALTER TABLE role_category_map DROP CONSTRAINT IF EXISTS role_category_map_category_check;
UPDATE reps SET category = 'sales' WHERE category = 'core_telesales';
UPDATE reps SET category_override = 'sales' WHERE category_override = 'core_telesales';
UPDATE role_category_map SET category = 'sales' WHERE category = 'core_telesales';
ALTER TABLE reps ADD CONSTRAINT reps_category_check
    CHECK (category IN ('sales', 'consultancy', 'management', 'other'));
ALTER TABLE reps ADD CONSTRAINT reps_category_override_check
    CHECK (category_override IN ('sales', 'consultancy', 'management', 'other'));
ALTER TABLE role_category_map ADD CONSTRAINT role_category_map_category_check
    CHECK (category IN ('sales', 'consultancy', 'management', 'other'));

-- org_id geçişi: org_id'siz kurulmuş veritabanlarında kolonlar eklenir
-- (mevcut satırlar 'rexven' olur) ve PK/UNIQUE/FK kısıtları org_id'yi
-- içerecek şekilde yeniden kurulur. Sıfırdan kurulumda CREATE'ler zaten
-- son hâli verdiği için blok aynı kısıtları yeniden kurar; veri kaybı
-- veya davranış değişikliği yoktur (idempotent).
ALTER TABLE events              ADD COLUMN IF NOT EXISTS org_id text NOT NULL DEFAULT 'rexven';
ALTER TABLE threads             ADD COLUMN IF NOT EXISTS org_id text NOT NULL DEFAULT 'rexven';
ALTER TABLE commitments         ADD COLUMN IF NOT EXISTS org_id text NOT NULL DEFAULT 'rexven';
ALTER TABLE sync_state          ADD COLUMN IF NOT EXISTS org_id text NOT NULL DEFAULT 'rexven';
ALTER TABLE identities          ADD COLUMN IF NOT EXISTS org_id text NOT NULL DEFAULT 'rexven';
ALTER TABLE thread_merges       ADD COLUMN IF NOT EXISTS org_id text NOT NULL DEFAULT 'rexven';
ALTER TABLE blocked_identifiers ADD COLUMN IF NOT EXISTS org_id text NOT NULL DEFAULT 'rexven';
ALTER TABLE blocked_domains     ADD COLUMN IF NOT EXISTS org_id text NOT NULL DEFAULT 'rexven';
ALTER TABLE reps                ADD COLUMN IF NOT EXISTS org_id text NOT NULL DEFAULT 'rexven';
ALTER TABLE role_category_map   ADD COLUMN IF NOT EXISTS org_id text NOT NULL DEFAULT 'rexven';
ALTER TABLE leads               ADD COLUMN IF NOT EXISTS org_id text NOT NULL DEFAULT 'rexven';
ALTER TABLE leads               ADD COLUMN IF NOT EXISTS full_name text;
ALTER TABLE leads               ADD COLUMN IF NOT EXISTS pusula_state text;
ALTER TABLE leads               ADD COLUMN IF NOT EXISTS pusula_state_at timestamptz;
ALTER TABLE leads DROP CONSTRAINT IF EXISTS leads_pusula_state_check;
ALTER TABLE leads ADD CONSTRAINT leads_pusula_state_check
    CHECK (pusula_state IS NULL OR pusula_state IN (
        'active', 'stale', 'aging', 'archived', 'nurture', 'closed'
    ));
CREATE INDEX IF NOT EXISTS idx_leads_pusula_state
    ON leads (org_id, pusula_state, owner_rep_id);
ALTER TABLE leads ADD COLUMN IF NOT EXISTS status_changed_at timestamptz;
ALTER TABLE leads ADD COLUMN IF NOT EXISTS status_changed_source text;
ALTER TABLE leads ADD COLUMN IF NOT EXISTS zoho_removed_at timestamptz;  -- Zoho'da silinmiş/dönüştürülmüş (lead_sync)
ALTER TABLE leads DROP CONSTRAINT IF EXISTS leads_status_changed_source_check;
ALTER TABLE leads ADD CONSTRAINT leads_status_changed_source_check
    CHECK (status_changed_source IS NULL OR status_changed_source IN (
        'gercek', 'tahmini'
    ));
CREATE INDEX IF NOT EXISTS idx_leads_karar_bekleyen
    ON leads (org_id, owner_rep_id, status_changed_at)
    WHERE status = 'Düşünmek İstiyor';

-- contacts / deals: mevcut DB'lere idempotent ekleme.
CREATE TABLE IF NOT EXISTS contacts (
    org_id         text NOT NULL DEFAULT 'rexven',
    contact_id     text NOT NULL,
    lead_id        text,
    thread_id      text,
    created_at     timestamptz,
    owner_rep_id   text,
    full_name      text,
    PRIMARY KEY (org_id, contact_id),
    FOREIGN KEY (org_id, thread_id) REFERENCES threads (org_id, thread_id)
);
ALTER TABLE contacts ADD COLUMN IF NOT EXISTS full_name text;
CREATE INDEX IF NOT EXISTS idx_contacts_thread ON contacts (org_id, thread_id);
CREATE INDEX IF NOT EXISTS idx_contacts_lead ON contacts (org_id, lead_id);

CREATE TABLE IF NOT EXISTS deals (
    org_id                 text NOT NULL DEFAULT 'rexven',
    deal_id                text NOT NULL,
    contact_id             text,
    lead_id                text,
    thread_id              text,
    stage                  text,
    amount                 numeric,
    created_at             timestamptz,
    closed_at              timestamptz,
    owner_rep_id           text,
    source                 text,
    cycle_start_at         timestamptz,
    cycle_start_reliable   boolean,
    PRIMARY KEY (org_id, deal_id),
    FOREIGN KEY (org_id, thread_id) REFERENCES threads (org_id, thread_id)
);
CREATE INDEX IF NOT EXISTS idx_deals_owner_created
    ON deals (org_id, owner_rep_id, created_at);
CREATE INDEX IF NOT EXISTS idx_deals_thread ON deals (org_id, thread_id);
CREATE INDEX IF NOT EXISTS idx_deals_contact ON deals (org_id, contact_id);

-- threads PK'sı değişeceği için ona bağımlı FK önce bırakılır.
ALTER TABLE identities DROP CONSTRAINT IF EXISTS identities_thread_id_fkey;
ALTER TABLE identities DROP CONSTRAINT IF EXISTS identities_org_id_thread_id_fkey;
ALTER TABLE leads DROP CONSTRAINT IF EXISTS leads_org_id_thread_id_fkey;
ALTER TABLE leads DROP CONSTRAINT IF EXISTS leads_thread_id_fkey;

-- threads: PK (org_id, thread_id) + segment FK'sı.
ALTER TABLE threads DROP CONSTRAINT IF EXISTS threads_org_id_segment_fkey;
ALTER TABLE threads DROP CONSTRAINT IF EXISTS threads_pkey;
ALTER TABLE threads ADD CONSTRAINT threads_pkey PRIMARY KEY (org_id, thread_id);
ALTER TABLE threads ADD CONSTRAINT threads_org_id_segment_fkey
    FOREIGN KEY (org_id, segment) REFERENCES segments (org_id, key);

-- identities: tekillik ve threads FK'sı org bazlı.
ALTER TABLE identities DROP CONSTRAINT IF EXISTS identities_id_type_id_value_key;
ALTER TABLE identities DROP CONSTRAINT IF EXISTS identities_org_id_id_type_id_value_key;
ALTER TABLE identities ADD CONSTRAINT identities_org_id_id_type_id_value_key
    UNIQUE (org_id, id_type, id_value);
ALTER TABLE identities ADD CONSTRAINT identities_org_id_thread_id_fkey
    FOREIGN KEY (org_id, thread_id) REFERENCES threads (org_id, thread_id);

ALTER TABLE leads DROP CONSTRAINT IF EXISTS leads_pkey;
ALTER TABLE leads ADD CONSTRAINT leads_pkey PRIMARY KEY (org_id, lead_id);
ALTER TABLE leads ADD CONSTRAINT leads_org_id_thread_id_fkey
    FOREIGN KEY (org_id, thread_id) REFERENCES threads (org_id, thread_id);

-- events: ingest tekilliği org bazlı.
ALTER TABLE events DROP CONSTRAINT IF EXISTS events_channel_source_ref_key;
ALTER TABLE events DROP CONSTRAINT IF EXISTS events_org_id_channel_source_ref_key;
ALTER TABLE events ADD CONSTRAINT events_org_id_channel_source_ref_key
    UNIQUE (org_id, channel, source_ref);

-- Kalan PK genişletmeleri (bunlara referans veren FK yok).
ALTER TABLE sync_state DROP CONSTRAINT IF EXISTS sync_state_pkey;
ALTER TABLE sync_state ADD CONSTRAINT sync_state_pkey
    PRIMARY KEY (org_id, source_name);
ALTER TABLE blocked_identifiers DROP CONSTRAINT IF EXISTS blocked_identifiers_pkey;
ALTER TABLE blocked_identifiers ADD CONSTRAINT blocked_identifiers_pkey
    PRIMARY KEY (org_id, id_type, id_value);
ALTER TABLE blocked_domains DROP CONSTRAINT IF EXISTS blocked_domains_pkey;
ALTER TABLE blocked_domains ADD CONSTRAINT blocked_domains_pkey
    PRIMARY KEY (org_id, domain);
ALTER TABLE reps DROP CONSTRAINT IF EXISTS reps_pkey;
ALTER TABLE reps ADD CONSTRAINT reps_pkey
    PRIMARY KEY (org_id, rep_id);
ALTER TABLE role_category_map DROP CONSTRAINT IF EXISTS role_category_map_pkey;
ALTER TABLE role_category_map ADD CONSTRAINT role_category_map_pkey
    PRIMARY KEY (org_id, zoho_role);

-- zoho_schema_snapshot: CRM alan metadata anlık görüntüsü.
-- scripts/zoho_schema_check.py ile karşılaştırılır; picklist kayması
-- (yeniden adlandırma vb.) sessizce bozulmasın diye drift raporu üretir.
CREATE TABLE IF NOT EXISTS zoho_schema_snapshot (
    org_id           text NOT NULL DEFAULT 'rexven',
    module           text NOT NULL,
    api_name         text NOT NULL,
    field_label      text,
    data_type        text,
    is_custom        boolean,
    picklist_values  jsonb,  -- picklist ise [{display_value, actual_value}, ...]
    captured_at      timestamptz DEFAULT now(),
    PRIMARY KEY (org_id, module, api_name)
);

-- call_outcomes: Zoho Calls sonuç picklist → kanonik outcome_key.
-- Ham değerler koda gömülmez; seed_rexven.sql ile doldurulur.
-- crm_calls ingester başında tek sorguda cache'ler.
CREATE TABLE IF NOT EXISTS call_outcomes (
    org_id        text NOT NULL DEFAULT 'rexven',
    raw_value     text NOT NULL,  -- Zoho'daki ham picklist değeri
    outcome_key   text NOT NULL,  -- kanonik anahtar (no_answer, demo_done, ...)
    category      text NOT NULL
        CHECK (category IN ('reached', 'not_reached', 'positive', 'negative', 'pending')),
    is_progress   boolean NOT NULL DEFAULT false,
    sort_order    int,
    PRIMARY KEY (org_id, raw_value)
);

-- call_statuses: Outgoing_Call_Status teknik durum (satış sonucu değil).
-- Örn. 'Tamamlandı' = connected. call_outcomes ile karıştırılmaz.
CREATE TABLE IF NOT EXISTS call_statuses (
    org_id      text NOT NULL DEFAULT 'rexven',
    raw_value   text NOT NULL,
    status_key  text NOT NULL,  -- connected | no_answer | failed | unknown
    PRIMARY KEY (org_id, raw_value)
);

-- rep_snapshots: temsilci günlük metrikleri (haftalık karşılaştırma).
-- scripts/take_snapshot.py yazar; (snapshot_date, rep_id) upsert.
CREATE TABLE IF NOT EXISTS rep_snapshots (
    snapshot_date   date NOT NULL,
    rep_id          text NOT NULL,
    bekleyen_lead   integer NOT NULL DEFAULT 0,
    kayip_randevu   integer NOT NULL DEFAULT 0,
    acik_taahhut    integer NOT NULL DEFAULT 0,
    tutulan_hafta   integer NOT NULL DEFAULT 0,
    bozulan_hafta   integer NOT NULL DEFAULT 0,
    PRIMARY KEY (snapshot_date, rep_id)
);

-- nudges.nudge_type bilinen değerler (serbest text; yeni tip eklenince güncelle):
-- pencere_aciliyor | kayip_randevu | gecikmis_taahhut | planlanmis_arama | karar_bekleyen | blok_ozeti

-- Hourly KPI messages are idempotent by rep/team and Istanbul work-hour slot.
CREATE TABLE IF NOT EXISTS kpi_nudge_sends (
    org_id       text NOT NULL DEFAULT 'rexven',
    rep_id       text NOT NULL,
    nudge_date   date NOT NULL,
    nudge_hour   smallint NOT NULL CHECK (nudge_hour BETWEEN 0 AND 23),
    scope        text NOT NULL CHECK (scope IN ('person', 'team')),
    status       text NOT NULL CHECK (status IN ('sending', 'sent', 'failed')),
    sent_at      timestamptz,
    failure      text,
    created_at   timestamptz NOT NULL DEFAULT now(),
    updated_at   timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (org_id, rep_id, nudge_date, nudge_hour, scope)
);

-- Temsilcinin CRM işlemleri (not, görev, lead/deal/contact oluşturma ve son
-- değişiklik). Kaynak: pusula/ingest/crm_actions.py; canlı ingest de yoksa
-- aynı tanımla oluşturur.
CREATE TABLE IF NOT EXISTS crm_actions (
    org_id        text NOT NULL DEFAULT 'rexven',
    module        text NOT NULL,
    record_id     text NOT NULL,
    action        text NOT NULL CHECK (action IN ('created', 'modified')),
    acted_at      timestamptz NOT NULL,
    actor_rep_id  text NOT NULL,
    created_at    timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (org_id, module, record_id, action, acted_at)
);
CREATE INDEX IF NOT EXISTS idx_crm_actions_actor_time
    ON crm_actions (org_id, actor_rep_id, acted_at);

-- ===========================================================================
-- Finans modülü (fin_*): Rexven LLC (USD), GmbH (EUR), TR (TRY).
-- Yalnız yönetici okur/yazar; erişim API'de (pusula/web/auth.finance_user)
-- zorlanır. Tutarlar kendi para biriminde numeric(18,2), işaretli
-- (+ giriş, − çıkış). USD çevirisi fin_fx_rates ile yapılır.
-- Banka kimlik bilgileri hiçbir tabloda tutulmaz: fin_accounts.credential_key
-- yalnız ortam değişkeni adının son ekidir (MERCURY_TOKEN_<KEY> vb.).
-- ===========================================================================

CREATE TABLE IF NOT EXISTS fin_companies (
    id              text PRIMARY KEY,  -- 'llc' | 'gmbh' | 'tr'
    name            text NOT NULL,
    country         text NOT NULL,
    base_currency   text NOT NULL CHECK (base_currency ~ '^[A-Z]{3}$'),
    -- Açıklama veya karşı tarafta geçince şirketler arası sayılan kalıplar (ILIKE).
    match_patterns  text[] NOT NULL DEFAULT '{}',
    sort            int NOT NULL DEFAULT 0
);

INSERT INTO fin_companies (id, name, country, base_currency, match_patterns, sort) VALUES
    ('llc',  'Rexven LLC',  'US', 'USD', ARRAY['%rexven llc%'], 1),
    ('gmbh', 'Rexven GmbH', 'DE', 'EUR', ARRAY['%rexven gmbh%'], 2),
    ('tr',   'Rexven TR',   'TR', 'TRY', ARRAY['%rexven%teknoloji%', '%rexven%a.ş%', '%rexven%ltd%'], 3)
ON CONFLICT (id) DO NOTHING;
-- LLC'nin Wise havaleleri bir süre eski adla ("Neshe LLC") gitti: TR ve GmbH'ye gelen bu paralar şirketler arası
UPDATE fin_companies SET match_patterns = match_patterns || ARRAY['%neshe llc%']
WHERE id = 'llc' AND NOT ('%neshe llc%' = ANY(match_patterns));
UPDATE fin_transactions SET category_id = 'ic_transfer', counterparty_company_id = 'llc'
WHERE company_id IN ('tr', 'gmbh') AND counterparty_company_id IS NULL AND user_edited_at IS NULL
  AND (counterparty ILIKE 'neshe llc%' OR description ILIKE 'neshe llc%' OR description ILIKE 'amir:neshe llc%');

CREATE TABLE IF NOT EXISTS fin_accounts (
    id                   bigserial PRIMARY KEY,
    company_id           text NOT NULL REFERENCES fin_companies (id),
    name                 text NOT NULL,
    institution          text NOT NULL,
    type                 text NOT NULL DEFAULT 'bank'
        CHECK (type IN ('bank', 'fintech', 'payment', 'card', 'shipping', 'other')),
    currency             text NOT NULL CHECK (currency ~ '^[A-Z]{3}$'),
    -- 'csv' ekstre yüklemesi, 'manual' elle bakiye; diğerleri API senkronu.
    provider             text NOT NULL DEFAULT 'manual'
        CHECK (provider IN ('mercury', 'wise', 'stripe', 'revolut', 'kuveytturk', 'garanti', 'rexven', 'kontoflux', 'csv', 'manual')),
    -- Sağlayıcıdaki hesap kimliği. Wise: '<profileId>:<balanceId>'.
    provider_account_id  text,
    -- Ortam değişkeni son eki (ör. LLC → MERCURY_TOKEN_LLC). Değer değil, ad.
    credential_key       text CHECK (credential_key ~ '^[A-Z0-9_]+$'),
    current_balance      numeric(18, 2) NOT NULL DEFAULT 0,
    balance_at           timestamptz,
    last_synced_at       timestamptz,
    sync_error           text,  -- son senkron hatası; başarılı senkron temizler
    sync_warning         text,  -- ör. Wise SCA: yalnız bakiye güncellendi
    active               boolean NOT NULL DEFAULT true,
    sort                 int NOT NULL DEFAULT 0,
    created_at           timestamptz NOT NULL DEFAULT now(),
    CHECK (provider IN ('csv', 'manual') OR credential_key IS NOT NULL)
);

-- Geçiş: yeni API sağlayıcıları (Kuveyt Türk, Garanti, Rexven, Kontoflux) için kısıt güncellenir.
ALTER TABLE fin_accounts DROP CONSTRAINT IF EXISTS fin_accounts_provider_check;
ALTER TABLE fin_accounts ADD CONSTRAINT fin_accounts_provider_check
    CHECK (provider IN ('mercury', 'wise', 'stripe', 'revolut', 'kuveytturk', 'garanti', 'rexven', 'kontoflux', 'csv', 'manual'));

-- Kart borcu elle girilmez, ekstreden hesaplanır. Ekstre borcu yazıyorsa
-- (Garanti "Toplam Borcunuz", hesap kesim günü) o borç + sonraki hareketler;
-- yazmıyorsa (Kuveyt ekran görüntüsü) ilk hareketten bu yana toplam.
ALTER TABLE fin_accounts DROP COLUMN IF EXISTS balance_entered_on;
ALTER TABLE fin_accounts ADD COLUMN IF NOT EXISTS anchor_on date;
ALTER TABLE fin_accounts ADD COLUMN IF NOT EXISTS anchor_balance numeric(18, 2);

CREATE TABLE IF NOT EXISTS fin_categories (
    id    text PRIMARY KEY,
    name  text NOT NULL,
    kind  text NOT NULL CHECK (kind IN ('in', 'out', 'transfer')),
    sort  int NOT NULL DEFAULT 0
);

INSERT INTO fin_categories (id, name, kind, sort) VALUES
    ('satis',       'Satış / Platform geliri',  'in',        1),
    ('diger_gir',   'Diğer giriş',              'in',        3),
    ('kargo',       'Kargo / Lojistik',         'out',      11),
    ('maas',        'Maaş + SGK + Vergi',       'out',      12),
    ('vergi',       'Vergi / KDV',              'out',      13),
    ('reklam',      'Reklam / Pazarlama',       'out',      14),
    ('yazilim',     'Yazılım / Abonelik',       'out',      15),
    ('danismanlik', 'Danışmanlık / Hukuk',      'out',      16),
    ('banka',       'Banka / Komisyon',         'out',      17),
    ('diger_cik',   'Diğer çıkış',              'out',      18),
    ('ic_transfer', 'Şirketler arası transfer', 'transfer', 20),
    ('hesap_arasi', 'Kendi hesapları arası',    'transfer', 21)
ON CONFLICT (id) DO NOTHING;

-- Hareketler. (account_id, external_id) tekil: senkron ve ekstre yüklemesi
-- ON CONFLICT DO NOTHING ile yazar, tekrar yükleme çift kayıt üretmez.
-- user_edited_at doluysa kategori / şirketler arası alanları kullanıcı
-- düzeltmiştir; otomatik eşleştirme bu satıra dokunmaz.
CREATE TABLE IF NOT EXISTS fin_transactions (
    id                       bigserial PRIMARY KEY,
    account_id               bigint NOT NULL REFERENCES fin_accounts (id) ON DELETE CASCADE,
    company_id               text NOT NULL REFERENCES fin_companies (id),
    booked_at                date NOT NULL,
    amount                   numeric(18, 2) NOT NULL,  -- işaretli: + giriş, − çıkış
    currency                 text NOT NULL CHECK (currency ~ '^[A-Z]{3}$'),
    description              text NOT NULL DEFAULT '',
    counterparty             text,
    category_id              text REFERENCES fin_categories (id),
    counterparty_company_id  text REFERENCES fin_companies (id),  -- doluysa şirketler arası
    external_id              text NOT NULL,  -- sağlayıcı id veya ekstre satır hash'i
    source                   text NOT NULL CHECK (source IN ('api', 'csv', 'manual')),
    user_edited_at           timestamptz,
    created_at               timestamptz NOT NULL DEFAULT now(),
    UNIQUE (account_id, external_id),
    CHECK (counterparty_company_id IS NULL OR counterparty_company_id <> company_id)
);
CREATE INDEX IF NOT EXISTS idx_fin_transactions_company_date
    ON fin_transactions (company_id, booked_at);
CREATE INDEX IF NOT EXISTS idx_fin_transactions_ic
    ON fin_transactions (counterparty_company_id) WHERE counterparty_company_id IS NOT NULL;

-- Kurlar: 1 birim para = usd_rate USD. USD her zaman 1, tabloda tutulmaz.
CREATE TABLE IF NOT EXISTS fin_fx_rates (
    date      date NOT NULL,
    currency  text NOT NULL CHECK (currency ~ '^[A-Z]{3}$'),
    usd_rate  numeric(18, 8) NOT NULL CHECK (usd_rate > 0),
    source    text NOT NULL DEFAULT 'ecb',
    PRIMARY KEY (date, currency)
);

-- Planlı nakit (projeksiyon): vadeli alacak/borç ve tekrarlayan kalemler.
-- amount yönsüz pozitif; işaret direction'dan gelir.
CREATE TABLE IF NOT EXISTS fin_planned_items (
    id            bigserial PRIMARY KEY,
    company_id    text NOT NULL REFERENCES fin_companies (id),
    direction     text NOT NULL CHECK (direction IN ('in', 'out')),
    title         text NOT NULL,
    counterparty  text,
    amount        numeric(18, 2) NOT NULL CHECK (amount >= 0),
    currency      text NOT NULL CHECK (currency ~ '^[A-Z]{3}$'),
    due_date      date NOT NULL,
    recurrence    text NOT NULL DEFAULT 'none' CHECK (recurrence IN ('none', 'weekly', 'monthly')),
    recur_until   date,
    probability   numeric(3, 2) NOT NULL DEFAULT 1 CHECK (probability BETWEEN 0 AND 1),
    status        text NOT NULL DEFAULT 'open' CHECK (status IN ('open', 'done', 'cancelled')),
    category_id   text REFERENCES fin_categories (id),
    notes         text,
    created_at    timestamptz NOT NULL DEFAULT now(),
    CHECK (recur_until IS NULL OR recur_until >= due_date)
);
CREATE INDEX IF NOT EXISTS idx_fin_planned_items_open
    ON fin_planned_items (company_id, due_date) WHERE status = 'open';

-- Haftalık bilanço: şirket × hafta (pazartesi). fx, kesinleştirmede
-- kilitlenen kurlardır ({"TRY": 0.0291, "EUR": 1.08} → usd_rate).
CREATE TABLE IF NOT EXISTS fin_snapshots (
    id          bigserial PRIMARY KEY,
    company_id  text NOT NULL REFERENCES fin_companies (id),
    week_date   date NOT NULL,
    locked      boolean NOT NULL DEFAULT false,
    locked_at   timestamptz,
    fx          jsonb NOT NULL DEFAULT '{}',
    notes       text NOT NULL DEFAULT '',
    created_at  timestamptz NOT NULL DEFAULT now(),
    UNIQUE (company_id, week_date),
    CHECK (extract(isodow FROM week_date) = 1)
);

CREATE TABLE IF NOT EXISTS fin_snapshot_lines (
    id           bigserial PRIMARY KEY,
    snapshot_id  bigint NOT NULL REFERENCES fin_snapshots (id) ON DELETE CASCADE,
    side         text NOT NULL CHECK (side IN ('asset', 'liability')),
    group_name   text NOT NULL,
    label        text NOT NULL,
    amount       numeric(18, 2) NOT NULL DEFAULT 0,
    currency     text NOT NULL CHECK (currency ~ '^[A-Z]{3}$'),
    -- Satırın kaynağı: hesap bakiyesi, açık planlı kalem, şirketler arası
    -- net transfer, cüzdan bakiyesi, tahmini vergi veya elle giriş. Yeni
    -- haftaya yalnız 'manual' kopyalanır.
    origin       text NOT NULL DEFAULT 'manual',
    -- Bilanço bölümü; side ile tutarlı (aktif: dönen/duran, pasif: KV/UV/özkaynak).
    section      text,
    sort         int NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS idx_fin_snapshot_lines_snapshot ON fin_snapshot_lines (snapshot_id);

-- Geçiş: bölüm kolonu ve genişleyen kaynak listesi (eski kurulumlar için).
ALTER TABLE fin_snapshot_lines ADD COLUMN IF NOT EXISTS section text;
ALTER TABLE fin_snapshot_lines DROP CONSTRAINT IF EXISTS fin_snapshot_lines_origin_check;
ALTER TABLE fin_snapshot_lines ADD CONSTRAINT fin_snapshot_lines_origin_check
    CHECK (origin IN ('account', 'planned', 'intercompany', 'wallet', 'receivable', 'tax', 'loan', 'payroll', 'manual'));
ALTER TABLE fin_snapshot_lines DROP CONSTRAINT IF EXISTS fin_snapshot_lines_section_check;
ALTER TABLE fin_snapshot_lines ADD CONSTRAINT fin_snapshot_lines_section_check
    CHECK (
        section IS NULL
        OR (side = 'asset' AND section IN ('current_assets', 'noncurrent_assets'))
        OR (side = 'liability' AND section IN ('current_liabilities', 'longterm_liabilities', 'equity'))
    );

-- Kilitli haftanın satırları değiştirilemez. UPDATE'te satır başka haftaya
-- taşınıyorsa hem eski hem yeni hafta kontrol edilir.
CREATE OR REPLACE FUNCTION fin_snapshot_lines_guard() RETURNS trigger
LANGUAGE plpgsql SET search_path = public AS $$
BEGIN
    IF EXISTS (
        SELECT 1 FROM fin_snapshots
        WHERE locked
          AND id IN (
              CASE WHEN TG_OP <> 'DELETE' THEN NEW.snapshot_id END,
              CASE WHEN TG_OP <> 'INSERT' THEN OLD.snapshot_id END
          )
    ) THEN
        RAISE EXCEPTION 'Bu hafta kesinleştirildi, satırlar değiştirilemez';
    END IF;
    IF TG_OP = 'DELETE' THEN
        RETURN OLD;
    END IF;
    RETURN NEW;
END $$;

DROP TRIGGER IF EXISTS fin_snapshot_lines_guard ON fin_snapshot_lines;
CREATE TRIGGER fin_snapshot_lines_guard
    BEFORE INSERT OR UPDATE OR DELETE ON fin_snapshot_lines
    FOR EACH ROW EXECUTE FUNCTION fin_snapshot_lines_guard();

-- Kilitli hafta güncellenemez, silinemez, kilidi açılamaz.
-- Kilitlenirken locked_at damgalanır.
CREATE OR REPLACE FUNCTION fin_snapshots_guard() RETURNS trigger
LANGUAGE plpgsql SET search_path = public AS $$
BEGIN
    IF OLD.locked THEN
        RAISE EXCEPTION 'Bu hafta kesinleştirildi, değiştirilemez';
    END IF;
    IF TG_OP = 'DELETE' THEN
        RETURN OLD;
    END IF;
    IF NEW.locked THEN
        NEW.locked_at := now();
    END IF;
    RETURN NEW;
END $$;

DROP TRIGGER IF EXISTS fin_snapshots_guard ON fin_snapshots;
CREATE TRIGGER fin_snapshots_guard
    BEFORE UPDATE OR DELETE ON fin_snapshots
    FOR EACH ROW EXECUTE FUNCTION fin_snapshots_guard();

-- Stratejik kararlar. company_id NULL = grup geneli.
CREATE TABLE IF NOT EXISTS fin_decisions (
    id            bigserial PRIMARY KEY,
    company_id    text REFERENCES fin_companies (id),
    title         text NOT NULL,
    description   text NOT NULL DEFAULT '',
    owner         text,
    status        text NOT NULL DEFAULT 'acik'
        CHECK (status IN ('acik', 'aksiyon', 'devam', 'tamam', 'iptal')),
    priority      text NOT NULL DEFAULT 'orta' CHECK (priority IN ('yuksek', 'orta', 'dusuk')),
    due_date      date,
    impact_usd    numeric(18, 2),  -- tahmini yıllık nakit etkisi, + / −
    meeting_date  date,
    created_at    timestamptz NOT NULL DEFAULT now(),
    updated_at    timestamptz NOT NULL DEFAULT now()
);

CREATE OR REPLACE FUNCTION fin_touch_updated_at() RETURNS trigger
LANGUAGE plpgsql SET search_path = public AS $$
BEGIN
    NEW.updated_at := now();
    RETURN NEW;
END $$;

DROP TRIGGER IF EXISTS fin_decisions_touch ON fin_decisions;
CREATE TRIGGER fin_decisions_touch
    BEFORE UPDATE ON fin_decisions
    FOR EACH ROW EXECUTE FUNCTION fin_touch_updated_at();

-- Otomatik kategori kuralları. pattern sadeleştirilmiş metindir (küçük harf,
-- Türkçe harfler ASCII, tek boşluk). exact: karşı taraf (yoksa açıklama)
-- birebir; contains: açıklama + karşı tarafta geçer. Öncelik: kullanıcı
-- kuralı > sistem kuralı; aynı kaynakta exact > contains. Kullanıcının
-- elle düzelttiği hareket kurallardan etkilenmez.
CREATE TABLE IF NOT EXISTS fin_category_rules (
    id           bigserial PRIMARY KEY,
    company_id   text REFERENCES fin_companies (id),  -- NULL = tüm şirketler
    direction    text NOT NULL DEFAULT 'any' CHECK (direction IN ('in', 'out', 'any')),
    match_type   text NOT NULL CHECK (match_type IN ('exact', 'contains')),
    pattern      text NOT NULL CHECK (length(pattern) >= 2),
    category_id  text NOT NULL REFERENCES fin_categories (id),
    source       text NOT NULL DEFAULT 'user' CHECK (source IN ('system', 'user')),
    label        text,  -- kullanıcıya gösterilen özgün yazım
    created_at   timestamptz NOT NULL DEFAULT now()
);
CREATE UNIQUE INDEX IF NOT EXISTS uq_fin_category_rules
    ON fin_category_rules (coalesce(company_id, ''), direction, match_type, pattern);

-- Hangi kuralın kategori verdiği; kural silinince bu satırlar geri alınır.
ALTER TABLE fin_transactions ADD COLUMN IF NOT EXISTS category_rule_id bigint;

-- Geçiş: kelime ortasında eşleşmesin diye tam kelimeye çevrilen sistem kalıpları; eklemeden önce
-- (ör. 'canva' → 'Odd Canvas Llc' yanlış eşleşmesi).
UPDATE fin_category_rules SET pattern = pattern || ' '
WHERE source = 'system' AND match_type = 'contains' AND pattern IN ('canva', 'notion', 'deel');

INSERT INTO fin_category_rules (direction, match_type, pattern, category_id, source)
SELECT v.direction, 'contains', v.pattern, v.category_id, 'system'
FROM (VALUES
    ('in', 'stripe', 'satis'), ('in', 'payoneer', 'satis'), ('in', 'paypal', 'satis'),
    ('in', 'amazon', 'satis'), ('in', 'shopify', 'satis'), ('in', 'etsy', 'satis'),
    ('in', 'trendyol', 'satis'), ('in', 'hepsiburada', 'satis'), ('in', 'iyzico', 'satis'),
    ('in', 'gumroad', 'satis'), ('in', 'paddle', 'satis'),
    ('out', 'refund for', 'satis'), ('out', 'chargeback', 'satis'),
    ('out', 'internal revenue service', 'vergi'), ('out', 'irs usataxpymt', 'vergi'),
    ('out', 'franchise tax', 'vergi'), ('out', 'sales tax', 'vergi'), ('out', 'finanzamt', 'vergi'),
    ('out', 'vergi', 'vergi'), ('out', 'kdv', 'vergi'), ('out', 'gib ', 'vergi'),
    ('out', 'sgk', 'maas'), ('out', 'gusto', 'maas'), ('out', 'payroll', 'maas'), ('out', 'deel ', 'maas'),
    ('out', 'rippling', 'maas'), ('out', 'maas', 'maas'), ('out', 'gehalt', 'maas'), ('out', 'lohn', 'maas'),
    ('out', 'facebk', 'reklam'), ('out', 'facebook', 'reklam'), ('out', 'meta ads', 'reklam'),
    ('out', 'google ads', 'reklam'), ('out', 'tiktok', 'reklam'), ('out', 'linkedin', 'reklam'),
    ('out', 'amazon web services', 'yazilim'), ('out', 'aws ', 'yazilim'), ('out', 'google workspace', 'yazilim'),
    ('out', 'gsuite', 'yazilim'), ('out', 'microsoft', 'yazilim'), ('out', 'adobe', 'yazilim'),
    ('out', 'slack', 'yazilim'), ('out', 'notion ', 'yazilim'), ('out', 'zoom.us', 'yazilim'),
    ('out', 'atlassian', 'yazilim'), ('out', 'github', 'yazilim'), ('out', 'openai', 'yazilim'),
    ('out', 'anthropic', 'yazilim'), ('out', 'canva ', 'yazilim'), ('out', 'figma', 'yazilim'),
    ('out', 'hubspot', 'yazilim'), ('out', 'zoho', 'yazilim'), ('out', 'godaddy', 'yazilim'),
    ('out', 'namecheap', 'yazilim'), ('out', 'cloudflare', 'yazilim'), ('out', 'vercel', 'yazilim'),
    ('out', 'supabase', 'yazilim'), ('out', 'shopify', 'yazilim'),
    ('out', 'dhl', 'kargo'), ('out', 'ups ', 'kargo'), ('out', 'fedex', 'kargo'), ('out', 'usps', 'kargo'),
    ('out', 'aras kargo', 'kargo'), ('out', 'yurtici', 'kargo'), ('out', 'mng kargo', 'kargo'),
    ('out', 'ptt', 'kargo'), ('out', 'shipentegra', 'kargo'), ('out', 'easyship', 'kargo'),
    ('out', 'shipbob', 'kargo'), ('out', 'shippo', 'kargo'),
    ('out', 'transfer fee', 'banka'), ('out', 'wire fee', 'banka'), ('out', 'service fee', 'banka'),
    ('out', 'bank fee', 'banka'), ('out', 'komisyon', 'banka'), ('out', 'commission', 'banka'),
    ('out', 'law ', 'danismanlik'), ('out', 'legal', 'danismanlik'), ('out', 'hukuk', 'danismanlik'),
    ('out', 'avukat', 'danismanlik'), ('out', 'consult', 'danismanlik'), ('out', 'muhasebe', 'danismanlik'),
    ('out', 'accounting', 'danismanlik'), ('out', 'cpa ', 'danismanlik'), ('out', 'noter', 'danismanlik'),
    -- Mercury IO kart satıcıları
    ('out', 'stamps.com', 'kargo'), ('out', 'shipstation', 'kargo'), ('out', 'auctane', 'kargo'),
    ('out', '17track', 'kargo'), ('out', '17returns', 'kargo'), ('out', 'nestshipper', 'kargo'),
    ('out', 'shiphunt', 'kargo'), ('out', 'runpod', 'yazilim'), ('out', 'oxylabs', 'yazilim'),
    ('out', 'erank', 'yazilim'), ('out', 'imyfone', 'yazilim'), ('out', 'manychat', 'yazilim'),
    ('out', 'openrouter', 'yazilim'), ('out', 'google cloud', 'yazilim'), ('out', 'x corp', 'reklam'),
    ('out', 'intl. transaction fee', 'banka'), ('in', 'mercury io cashback', 'diger_gir')
) AS v(direction, pattern, category_id)
ON CONFLICT DO NOTHING;

-- LLC: satıcı cüzdanı ve vergi. Satıcılar cüzdanlarına Wise, Mercury ve
-- Stripe'tan para yükler; açıklamaya 'REX-<müşteri no>' yazarlar. Bu para
-- gelir değil, satıcıya borçtur. Üreticilere ödenecek tutar da borçtur.
-- ABD vergisi bu borçlar düşüldükten sonra kalan net varlık üzerinden.
INSERT INTO fin_categories (id, name, kind, sort) VALUES
    ('cuzdan',  'Satıcı cüzdan yüklemesi', 'in',  4),
    ('uretici', 'Üretici ödemesi',         'out',  9)
ON CONFLICT (id) DO NOTHING;

-- Ortaklara operating agreement ile ödenen guaranteed payment (gider) ve
-- serbest çalışan / contractor ödemeleri.
INSERT INTO fin_categories (id, name, kind, sort) VALUES
    ('ortak',     'Ortak ödemesi (guaranteed payment)', 'out', 12),
    ('yuklenici', 'Yüklenici (contractor)',             'out', 12)
ON CONFLICT (id) DO NOTHING;

-- LLC ortakları ve yüklenicileri: karşı taraf adı birebir (her iki yön: iade
-- girişi de aynı kategoride netleşir). Kullanıcının verdiği liste.
INSERT INTO fin_category_rules (company_id, direction, match_type, pattern, category_id, source, label)
SELECT 'llc', 'any', 'exact', v.pattern, v.category_id, 'user', v.label
FROM (VALUES
    ('yusuf aras', 'ortak', 'yusuf aras'),
    ('muhammet ibrahim guzelsoy', 'ortak', 'muhammet ibrahim güzelsoy'),
    ('mustafa eren tuna', 'ortak', 'mustafa eren tuna'),
    ('yusuf ali nazlum', 'ortak', 'yusuf ali nazlum'),
    ('mehmet tek', 'ortak', 'mehmet tek'),
    ('zafer karakaya', 'yuklenici', 'zafer karakaya'),
    ('murat fatih yilmaz', 'yuklenici', 'Murat Fatih YILMAZ'),
    ('muhammed erkam guzel', 'yuklenici', 'MUHAMMED ERKAM GÜZEL')
) AS v(pattern, category_id, label)
ON CONFLICT DO NOTHING;

-- Geçiş: kurallar mevcut hareketlere uygulanır (elle düzeltilmişler hariç).
-- Ad sadeleştirme pusula.finance.analytics.rule_key ile aynı.
UPDATE fin_transactions t SET category_id = r.category_id, category_rule_id = r.id
FROM fin_category_rules r
WHERE r.company_id = 'llc' AND r.match_type = 'exact' AND r.category_id IN ('ortak', 'yuklenici')
  AND t.company_id = 'llc' AND t.user_edited_at IS NULL AND t.counterparty_company_id IS NULL
  AND (t.category_id IS NULL OR t.category_rule_id IS NOT NULL)
  AND regexp_replace(btrim(lower(translate(t.counterparty, 'çğıİIöşüÇĞÖŞÜâîû', 'cgiiiosucgosuaiu'))), '\s+', ' ', 'g')
      = r.pattern;

-- LLC'de Stripe tahsilatı satıcı cüzdan yüklemesidir (genel 'stripe' → satış
-- kuralından önce gelir: şirkete özel kural).
INSERT INTO fin_category_rules (company_id, direction, match_type, pattern, category_id, source)
VALUES ('llc', 'in', 'contains', 'stripe', 'cuzdan', 'system')
ON CONFLICT DO NOTHING;

-- Geçiş: genel kuralla 'satış' olmuş LLC Stripe tahsilatları ve REX
-- referanslı girişler yeniden sınıflansın; REX referanslı girişler kendi
-- hesapları arası aktarım olamaz (yanlış eşleşmeler geri alınır).
UPDATE fin_transactions SET category_id = NULL, category_rule_id = NULL
WHERE company_id = 'llc' AND amount > 0 AND user_edited_at IS NULL
  AND counterparty_company_id IS NULL
  AND (
      (category_id = 'satis' AND category_rule_id IS NOT NULL
       AND (counterparty = 'Stripe' OR description ~* '(^|[^a-z0-9])rex[^a-z0-9]{0,3}[0-9]'))
      OR (category_id = 'hesap_arasi' AND category_rule_id IS NULL
          AND description ~* '(^|[^a-z0-9])rex[^a-z0-9]{0,3}[0-9]')
  );

-- Elle girilen cüzdan bakiyeleri. kind: seller (satıcıların harcanmamış
-- parası) | producer (üreticiye ödenecek; negatifse verilen avans).
CREATE TABLE IF NOT EXISTS fin_wallets (
    id          bigserial PRIMARY KEY,
    company_id  text NOT NULL REFERENCES fin_companies (id),
    kind        text NOT NULL CHECK (kind IN ('seller', 'producer')),
    name        text NOT NULL CHECK (length(name) BETWEEN 1 AND 120),
    balance     numeric(18, 2) NOT NULL DEFAULT 0,
    currency    text NOT NULL DEFAULT 'USD' CHECK (currency ~ '^[A-Z]{3}$'),
    as_of       date NOT NULL DEFAULT current_date,
    notes       text,
    active      boolean NOT NULL DEFAULT true,
    sort        int NOT NULL DEFAULT 0,
    updated_at  timestamptz NOT NULL DEFAULT now(),
    UNIQUE (company_id, kind, name)
);

DROP TRIGGER IF EXISTS fin_wallets_touch ON fin_wallets;
CREATE TRIGGER fin_wallets_touch
    BEFORE UPDATE ON fin_wallets
    FOR EACH ROW EXECUTE FUNCTION fin_touch_updated_at();

-- Geçiş: Rexven platform cüzdanları her gün otomatik yazılır (source
-- 'rexven'); aynı ad günlük satırlarla tarihçe tutar, geçmiş hafta
-- bilançosu o günün bakiyesini bulur.
ALTER TABLE fin_wallets ADD COLUMN IF NOT EXISTS source text NOT NULL DEFAULT 'manual';
ALTER TABLE fin_wallets DROP CONSTRAINT IF EXISTS fin_wallets_source_check;
ALTER TABLE fin_wallets ADD CONSTRAINT fin_wallets_source_check CHECK (source IN ('manual', 'rexven'));
ALTER TABLE fin_wallets DROP CONSTRAINT IF EXISTS fin_wallets_company_id_kind_name_key;
ALTER TABLE fin_wallets DROP CONSTRAINT IF EXISTS fin_wallets_company_kind_name_day_key;
ALTER TABLE fin_wallets ADD CONSTRAINT fin_wallets_company_kind_name_day_key UNIQUE (company_id, kind, name, as_of);

-- Rexven internal API refresh token'ı: her kullanımda yenisi döner, eskisi
-- geçersizleşir; tek kopya burada (ortam değişkeni yalnız ilk / yeniden başlatma).
CREATE TABLE IF NOT EXISTS fin_provider_tokens (
    provider       text PRIMARY KEY,
    refresh_token  text NOT NULL,
    expires_at     timestamptz,
    updated_at     timestamptz NOT NULL DEFAULT now()
);

-- Ödeme kuruluşlarında tahsil edilmiş, henüz bankaya yatmamış net tutar
-- (iyzico / Lidio, komisyon düşülmüş). Günde bir satır; bilanço o pazara
-- kadarki son değeri alacak olarak yazar.
CREATE TABLE IF NOT EXISTS fin_receivables (
    id          bigserial PRIMARY KEY,
    company_id  text NOT NULL REFERENCES fin_companies (id),
    source      text NOT NULL CHECK (source IN ('iyzico', 'lidio')),
    as_of       date NOT NULL,
    amount      numeric(18, 2) NOT NULL,
    currency    text NOT NULL CHECK (currency ~ '^[A-Z]{3}$'),
    notes       text NOT NULL DEFAULT '',
    updated_at  timestamptz NOT NULL DEFAULT now(),
    UNIQUE (company_id, source, as_of)
);
-- Sağlayıcının ödendi dediği ama bankaya (Kuveyt Ana Hesap) düşmeyen tutar:
-- alacak olarak kalır, para havada kaybolmaz. transit: [{day, amount, late}].
ALTER TABLE fin_receivables ADD COLUMN IF NOT EXISTS in_transit numeric(18, 2) NOT NULL DEFAULT 0;
ALTER TABLE fin_receivables ADD COLUMN IF NOT EXISTS transit jsonb NOT NULL DEFAULT '[]';
ALTER TABLE fin_receivables ADD COLUMN IF NOT EXISTS notified_at timestamptz;

-- Vergi ayarı (şirket başına). Kâr = bugünkü net varlık − yıl başı net
-- varlık + kâr dağıtımı − konulan sermaye; senaryolar bu kârı ortaklık /
-- C-Corp olarak vergiler. partners: [{"name": "...", "share": "0.06"}].
CREATE TABLE IF NOT EXISTS fin_tax_settings (
    company_id             text PRIMARY KEY REFERENCES fin_companies (id),
    year_start_net_assets  numeric(18, 2),
    distributions          numeric(18, 2) NOT NULL DEFAULT 0,
    contributions          numeric(18, 2) NOT NULL DEFAULT 0,
    structure              text NOT NULL DEFAULT 'partnership'
        CHECK (structure IN ('partnership', 'ccorp')),
    dividend_ratio         numeric(6, 4) NOT NULL DEFAULT 0 CHECK (dividend_ratio BETWEEN 0 AND 1),
    fdii_share             numeric(6, 4) CHECK (fdii_share BETWEEN 0 AND 1),
    partners               jsonb NOT NULL DEFAULT '[]',
    updated_at             timestamptz NOT NULL DEFAULT now()
);

-- Geçiş: "ABD'de faaliyet yok" seçeneği kaldırıldı; yalnız LLC çok ortaklı / C-Corp.
UPDATE fin_tax_settings SET structure = 'partnership' WHERE structure = 'none';
ALTER TABLE fin_tax_settings DROP CONSTRAINT IF EXISTS fin_tax_settings_structure_check;
ALTER TABLE fin_tax_settings ADD CONSTRAINT fin_tax_settings_structure_check
    CHECK (structure IN ('partnership', 'ccorp'));

-- Geçiş: ilk sürümün oran senaryoları (varlık üzerinden) kaldırıldı.
DROP TABLE IF EXISTS fin_tax_scenarios;

-- Personel maliyeti: kişi başına ödeme kanalı (aylık). Hesap pusula/finance/payroll.py.
-- bordro yalnız tr (AŞ) / gmbh; LLC, freelancer ve Bağ-Kur gibi kalemler sozlesme.
CREATE TABLE IF NOT EXISTS fin_payroll (
    id          bigserial PRIMARY KEY,
    person      text NOT NULL CHECK (length(person) BETWEEN 1 AND 120),
    unit        text NOT NULL DEFAULT '',
    c_level     boolean NOT NULL DEFAULT false,
    start_date  date,
    company_id  text NOT NULL REFERENCES fin_companies (id),
    kind        text NOT NULL CHECK (kind IN ('bordro', 'sozlesme')),
    currency    text NOT NULL CHECK (currency ~ '^[A-Z]{3}$'),
    amount      numeric(18, 2) NOT NULL CHECK (amount >= 0),
    basis       text NOT NULL DEFAULT 'net' CHECK (basis IN ('net', 'brut')),
    meal        numeric(18, 2) NOT NULL DEFAULT 0 CHECK (meal >= 0),
    label       text,
    active      boolean NOT NULL DEFAULT true,
    notes       text,
    sort        integer NOT NULL DEFAULT 0,
    created_at  timestamptz NOT NULL DEFAULT now(),
    CHECK (kind = 'sozlesme' OR company_id IN ('tr', 'gmbh'))
);

-- Maaş ve prim pusulası (pusula/finance/compass.py). Geçmiş prim tablosundan aylık:
-- şirket geneli kar / havuz / donation (person NULL), kişi başı havuz_prim, satis_prim,
-- paket (maaş + multinet). Plan: yıl başına zam kuralları ve kişiye özel kararlar.
CREATE TABLE IF NOT EXISTS fin_comp_history (
    id        bigserial PRIMARY KEY,
    month     date NOT NULL CHECK (extract(day FROM month) = 1),
    person    text,
    kind      text NOT NULL CHECK (kind IN ('kar', 'havuz', 'donation', 'havuz_prim', 'satis_prim', 'paket')),
    currency  text NOT NULL CHECK (currency ~ '^[A-Z]{3}$'),
    amount    numeric(18, 2) NOT NULL
);
CREATE INDEX IF NOT EXISTS fin_comp_history_month ON fin_comp_history (month);

CREATE TABLE IF NOT EXISTS fin_comp_plan (
    year        integer PRIMARY KEY,
    params      jsonb NOT NULL DEFAULT '{}',
    people      jsonb NOT NULL DEFAULT '{}',
    updated_at  timestamptz NOT NULL DEFAULT now(),
    approved_at timestamptz,  -- plan onayı: dağıtılabilir nakit yedeği onaylı planı kullanır
    approved_by text
);
ALTER TABLE fin_comp_plan ADD COLUMN IF NOT EXISTS approved_at timestamptz;
ALTER TABLE fin_comp_plan ADD COLUMN IF NOT EXISTS approved_by text;

-- Geçiş: Wise'ta iptal edilen giden transferin iade bacağı ayrı kimlik alır
-- (referans + ':iade'); eskiden çıkış bacağı aynı referansa takılıp kayboluyordu.
-- Yeniden senkron eksik çıkış bacaklarını ekler.
UPDATE fin_transactions t SET external_id = t.external_id || ':iade'
FROM fin_accounts a
WHERE a.id = t.account_id AND a.provider = 'wise' AND t.amount > 0
  AND t.description LIKE 'Sent money to %' AND t.external_id NOT LIKE '%:iade';

-- Rexven TR (KuveytTürk): ofis kirası ayrı kategori; Türk bankası açıklama
-- kalıpları. Karşı taraf açıklamadaki 'Gönderen:/Alıcı:'dan doldurulur
-- (pusula.finance.statement.bank_counterparty); şirketin kendisine giden/gelen
-- havale ve döviz alış-satışı kendi hesapları arasıdır. 'REX-<üye no>'
-- havaleler TL satıcı cüzdanıdır (kodda, kurallardan önce).
INSERT INTO fin_categories (id, name, kind, sort) VALUES
    ('kira', 'Kira / Ofis', 'out', 17)
ON CONFLICT (id) DO NOTHING;

INSERT INTO fin_category_rules (company_id, direction, match_type, pattern, category_id, source)
SELECT 'tr', v.direction, v.match_type, v.pattern, v.category_id, 'system'
FROM (VALUES
    ('any', 'contains', 'doviz satis', 'hesap_arasi'),
    ('any', 'contains', 'doviz alis', 'hesap_arasi'),
    ('any', 'contains', 'virman', 'hesap_arasi'),
    ('any', 'exact', 'rexven teknoloji anonim sirketi', 'hesap_arasi'),
    ('any', 'exact', 'rexven', 'hesap_arasi'),
    ('in', 'contains', 'lidio', 'satis'),
    ('in', 'contains', 'iyzi', 'satis'),
    ('in', 'contains', 'plan ', 'satis'),
    ('in', 'contains', 'reco ', 'satis'),
    ('in', 'contains', 'premium', 'satis'),
    ('in', 'contains', 'uyelik', 'satis'),
    ('out', 'contains', 'cari donem prim', 'maas'),
    ('out', 'contains', 'kidem tazminati', 'maas'),
    ('out', 'contains', 'multinet', 'maas'),
    ('out', 'contains', 'kira bedeli', 'kira'),
    ('out', 'contains', 'workinton', 'kira'),
    ('out', 'contains', 'smmm', 'danismanlik'),
    ('out', 'contains', 'fon transfer odenmesi ucreti', 'banka'),
    ('out', 'contains', 'tahsil ucreti', 'banka'),
    ('out', 'contains', 'tahsis komisyonu', 'banka')
) AS v(direction, match_type, pattern, category_id)
ON CONFLICT DO NOTHING;

-- Finans uyarıları (pusula.finance.alerts; tablo yoksa ilk istekte de kurulur).
-- Rexven üretici ödemeleri (supplierPayout) NetBird'e bağlı senkrondan yazılır;
-- banka çıkışı bu kayıtlarla eşleşmezse 'uretici' uyarısı açılır.
CREATE TABLE IF NOT EXISTS fin_alerts (
    id          bigserial PRIMARY KEY,
    kind        text NOT NULL CHECK (kind IN ('uretici', 'abonelik', 'olagandisi')),
    tx_id       bigint NOT NULL REFERENCES fin_transactions (id) ON DELETE CASCADE,
    reason      text NOT NULL,
    status      text NOT NULL DEFAULT 'acik' CHECK (status IN ('acik', 'guven', 'riskli', 'kapandi')),
    remind_at   timestamptz,
    decided_at  timestamptz,
    notified_at timestamptz,
    created_at  timestamptz NOT NULL DEFAULT now(),
    UNIQUE (kind, tx_id)
);
CREATE INDEX IF NOT EXISTS fin_alerts_status ON fin_alerts (status);

CREATE TABLE IF NOT EXISTS fin_producer_payouts (
    log_id      bigint PRIMARY KEY,
    wallet_id   bigint NOT NULL,
    user_id     bigint NOT NULL,
    currency    text NOT NULL CHECK (currency ~ '^[A-Z]{3}$'),
    amount      numeric(18, 2) NOT NULL,
    paid_at     timestamptz NOT NULL,
    description text NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS fin_producer_payouts_paid ON fin_producer_payouts (paid_at);

CREATE TABLE IF NOT EXISTS fin_payout_scans (
    wallet_id     bigint PRIMARY KEY,
    producer      text NOT NULL DEFAULT '',
    currency      text NOT NULL,
    scanned_until timestamptz NOT NULL
);

-- Kuveyt'ten giden Glozhen ve DKMN ödemeleri kategorisiz kalıyordu; üretici
-- ödemesi denetimi kategoriden çalıştığı için kural eklenir ve geçmişe uygulanır.
INSERT INTO fin_category_rules (direction, match_type, pattern, category_id, source)
VALUES ('out', 'contains', 'glozhen', 'uretici', 'system'), ('out', 'contains', 'dkmn gumus', 'uretici', 'system')
ON CONFLICT DO NOTHING;

UPDATE fin_transactions t SET category_id = r.category_id, category_rule_id = r.id
FROM fin_category_rules r
WHERE r.source = 'system' AND r.match_type = 'contains' AND r.pattern IN ('glozhen', 'dkmn gumus')
  AND t.amount < 0 AND t.category_id IS NULL AND t.user_edited_at IS NULL AND t.counterparty_company_id IS NULL
  AND regexp_replace(lower(translate(coalesce(t.counterparty, '') || ' ' || t.description, 'çğıİIöşüÇĞÖŞÜâîû', 'cgiiiosucgosuaiu')), '\s+', ' ', 'g')
      LIKE '%' || r.pattern || '%';

-- RLS açık, politika yok: Supabase anon/authenticated rolleri finans
-- tablolarını okuyamaz; uygulama tablo sahibi olarak bağlanır.
DO $$
DECLARE t text;
BEGIN
    FOREACH t IN ARRAY ARRAY[
        'fin_companies', 'fin_accounts', 'fin_categories', 'fin_transactions', 'fin_fx_rates',
        'fin_planned_items', 'fin_snapshots', 'fin_snapshot_lines', 'fin_decisions',
        'fin_category_rules', 'fin_wallets', 'fin_tax_settings', 'fin_provider_tokens',
        'fin_receivables', 'fin_payroll', 'fin_comp_history', 'fin_comp_plan',
        'fin_alerts', 'fin_producer_payouts', 'fin_payout_scans'
    ]
    LOOP
        EXECUTE format('ALTER TABLE %I ENABLE ROW LEVEL SECURITY', t);
    END LOOP;
END $$;

-- Kredi kartı borç ödemesi: banka kart harcamalarının dökümünü vermez; ödeme tek kalem gider
-- olarak sayılır (aylık sonuçta kendi satırı). Ekstre yüklenirse kalemlere ayrılabilir.
INSERT INTO fin_categories (id, name, kind, sort) VALUES
    ('kredi_karti', 'Kredi kartı ödemesi (döküm yok)', 'out', 18)
ON CONFLICT (id) DO NOTHING;

INSERT INTO fin_category_rules (company_id, direction, match_type, pattern, category_id, source)
VALUES ('tr', 'out', 'contains', 'kredi karti no', 'kredi_karti', 'system')
ON CONFLICT DO NOTHING;

-- Girişimci alacakları: Rexven cüzdanına para gelmeden borç olarak yüklenen bakiye
-- (taramadan, log_id tekil) ve panel dışı borçlar (elle). Bkz. pusula/finance/loans.py
CREATE TABLE IF NOT EXISTS fin_seller_loans (
    id          bigserial PRIMARY KEY,
    company_id  text NOT NULL,
    seller_id   bigint,
    name        text NOT NULL,
    kind        text NOT NULL CHECK (kind IN ('verilen', 'odeme')),
    amount      numeric(14, 2) NOT NULL CHECK (amount > 0),
    currency    text NOT NULL CHECK (currency ~ '^[A-Z]{3}$'),
    day         date NOT NULL,
    note        text NOT NULL DEFAULT '',
    source      text NOT NULL CHECK (source IN ('rexven', 'manuel')),
    log_id      bigint UNIQUE,
    notified_at timestamptz,
    created_at  timestamptz NOT NULL DEFAULT now(),
    -- Rexven kaydı onay bekler; bilanço / vergi yalnız 'onayli' kayıtları alır
    status      text NOT NULL DEFAULT 'bekliyor' CHECK (status IN ('bekliyor', 'onayli', 'red')),
    decided_by  text,
    decided_at  timestamptz
);
CREATE INDEX IF NOT EXISTS fin_seller_loans_day ON fin_seller_loans (day);

CREATE TABLE IF NOT EXISTS fin_seller_loan_reminders (
    seller_key  text PRIMARY KEY,
    reminded_at timestamptz NOT NULL
);

ALTER TABLE fin_seller_loans ENABLE ROW LEVEL SECURITY;
ALTER TABLE fin_seller_loan_reminders ENABLE ROW LEVEL SECURITY;

-- İadeler. Platform cüzdan iadesi: satıcının cüzdandaki parasını geri
-- göndermek; gider değil, satıcıya borç kapanır (cüzdan yüklemesinin tersi).
-- Hizmet satış iadesi: Premium / Plus / kamp vb. ücret iadesi; aylık sonuçta
-- hizmet gelirinden düşer.
INSERT INTO fin_categories (id, name, kind, sort) VALUES
    ('cuzdan_iade', 'Platform cüzdan iadesi', 'out', 5),
    ('hizmet_iade', 'Hizmet satış iadesi',    'out', 5)
ON CONFLICT (id) DO NOTHING;

-- Girişimcinin dolar cüzdanından elle kesilen hizmet bedeli (Re-Co, Premium, kamp):
-- CRM'de TR satışı, gelir tablosunda LLC'ye taşınır. Bkz. pusula/finance/wallet_services.py
CREATE TABLE IF NOT EXISTS fin_wallet_services (
    log_id     bigint PRIMARY KEY,
    seller_id  bigint,
    name       text NOT NULL,
    amount     numeric(14, 2) NOT NULL,
    currency   text NOT NULL,
    day        date NOT NULL,
    note       text NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS fin_wallet_services_day ON fin_wallet_services (day);
ALTER TABLE fin_wallet_services ENABLE ROW LEVEL SECURITY;

-- Rexven'in Mercury / Wise'tan algılayıp satıcı cüzdanına yazdığı yüklemeler
-- (sellerCredit · mercury_deposit / wise_deposit). Banka hareketiyle tutar ve
-- gün üzerinden birebir eşleşir, eşleşen hareket cüzdan yüklemesi olur.
-- Bkz. pusula/finance/deposits.py
CREATE TABLE IF NOT EXISTS fin_rexven_deposits (
    log_id      bigint PRIMARY KEY,
    provider    text NOT NULL CHECK (provider IN ('mercury', 'wise')),
    seller_id   bigint,
    amount      numeric(14, 2) NOT NULL,
    currency    text NOT NULL,
    day         date NOT NULL,
    bank_tx_id  bigint UNIQUE REFERENCES fin_transactions (id) ON DELETE SET NULL,
    created_at  timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS fin_rexven_deposits_day ON fin_rexven_deposits (day);
ALTER TABLE fin_rexven_deposits ENABLE ROW LEVEL SECURITY;

-- Tedarikçi kategorisi üretici ödemesiyle birleşti (2026-12-07): hareketler, planlı
-- kalemler ve kurallar 'uretici'ye taşınır, kategori silinir.
UPDATE fin_transactions SET category_id = 'uretici' WHERE category_id = 'tedarikci';
UPDATE fin_planned_items SET category_id = 'uretici' WHERE category_id = 'tedarikci';
DELETE FROM fin_category_rules t WHERE t.category_id = 'tedarikci' AND EXISTS (
    SELECT 1 FROM fin_category_rules u WHERE u.category_id = 'uretici' AND u.id <> t.id
      AND coalesce(u.company_id, '') = coalesce(t.company_id, '') AND u.direction = t.direction
      AND u.match_type = t.match_type AND u.pattern = t.pattern);
UPDATE fin_category_rules SET category_id = 'uretici' WHERE category_id = 'tedarikci';
DELETE FROM fin_categories WHERE id = 'tedarikci';

-- Hiç kullanılmamış Proje geliri kaldırıldı (2026-12-07). Bağlı hareket / kural /
-- planlı kalem yoktu.
DELETE FROM fin_categories c WHERE c.id = 'proje'
  AND NOT EXISTS (SELECT 1 FROM fin_transactions t WHERE t.category_id = c.id)
  AND NOT EXISTS (SELECT 1 FROM fin_category_rules r WHERE r.category_id = c.id)
  AND NOT EXISTS (SELECT 1 FROM fin_planned_items p WHERE p.category_id = c.id);

-- Personel yemek / yan hak (Multinet; banka havalesi ve Garanti kartı) maaştan
-- ayrıldı. Affiliate gelirleri: Clemta (Startup Law Consultancy), Mercury
-- referans bonusları ("Cash bonus for …"), Kittl. Aylık sonuçta ayrı gelir satırı.
INSERT INTO fin_categories (id, name, kind, sort) VALUES
    ('affiliate', 'Affiliate gelirleri', 'in', 2),
    ('personel_yan', 'Personel yemek / Yan hak', 'out', 12)
ON CONFLICT (id) DO NOTHING;
UPDATE fin_category_rules SET category_id = 'personel_yan'
WHERE category_id = 'maas' AND match_type = 'contains' AND pattern = 'multinet';
UPDATE fin_transactions SET category_id = 'personel_yan'
WHERE category_id = 'maas' AND amount < 0
  AND lower(translate(description || ' ' || coalesce(counterparty, ''), 'İI', 'ii')) LIKE '%multinet%';

INSERT INTO fin_category_rules (company_id, direction, match_type, pattern, category_id, source)
SELECT 'llc', 'in', v.match_type, v.pattern, 'affiliate', 'system'
FROM (VALUES
    ('contains', 'cash bonus for'),
    ('exact', 'startup law consultancy, inc.'),
    ('contains', 'clemta'),
    ('contains', 'kittl')
) AS v(match_type, pattern)
ON CONFLICT DO NOTHING;
UPDATE fin_transactions SET category_id = 'affiliate', category_rule_id = NULL
WHERE company_id = 'llc' AND amount > 0 AND user_edited_at IS NULL AND counterparty_company_id IS NULL
  AND (category_id IS NULL OR category_rule_id IS NOT NULL)
  AND (description ILIKE 'cash bonus for%' OR counterparty = 'Startup Law Consultancy, Inc.'
       OR description ILIKE '%kittl%' OR description ILIKE '%clemta%');

-- Çalışana verilen borç / maaş avansı: muhasebede 196 Personel Avansları
-- (maaştan düşülmeyecek borçta 135 Personelden Alacaklar). Gider değil alacak;
-- geri ödeme girişi de aynı kategoride netleşir.
INSERT INTO fin_categories (id, name, kind, sort) VALUES
    ('personel_avans', 'Personel avansı / Çalışana borç', 'out', 12)
ON CONFLICT (id) DO NOTHING;

-- Ofis faturaları: elektrik, doğalgaz, su (muhasebede 770 Genel Yönetim Giderleri,
-- enerji ve su). İnternet telekom kategorisinde; Superonline kuralı tek fatura
-- numarasına bağlıydı, sonraki faturalar kategorisiz kalıyordu.
INSERT INTO fin_categories (id, name, kind, sort) VALUES
    ('ofis_fatura', 'Elektrik / Doğalgaz / Su', 'out', 17)
ON CONFLICT (id) DO NOTHING;
UPDATE fin_categories SET name = 'Telekom / İnternet / Çağrı merkezi' WHERE id = 'telekom';
UPDATE fin_transactions SET category_rule_id = NULL
WHERE category_rule_id IN (SELECT id FROM fin_category_rules WHERE category_id = 'telekom' AND match_type = 'exact' AND pattern LIKE 'superonline%');
DELETE FROM fin_category_rules WHERE category_id = 'telekom' AND match_type = 'exact' AND pattern LIKE 'superonline%';

INSERT INTO fin_category_rules (company_id, direction, match_type, pattern, category_id, source)
SELECT 'tr', 'out', 'contains', v.pattern, v.category_id, 'system'
FROM (VALUES
    ('superonline', 'telekom'),
    ('turk telekom', 'telekom'),
    ('turknet', 'telekom'),
    ('vodafone', 'telekom'),
    ('enerjisa', 'ofis_fatura'),
    ('ck bogazici', 'ofis_fatura'),
    ('igdas', 'ofis_fatura'),
    ('dogalgaz', 'ofis_fatura'),
    ('elektrik fatura', 'ofis_fatura'),
    ('su fatura', 'ofis_fatura')
) AS v(pattern, category_id)
ON CONFLICT DO NOTHING;
UPDATE fin_transactions t SET category_id = 'telekom'
WHERE company_id = 'tr' AND amount < 0 AND category_id IS NULL AND user_edited_at IS NULL
  AND counterparty_company_id IS NULL AND description ILIKE 'superonline%';

-- Ara depo / depolama hizmeti (fulfillment, antrepo): muhasebede 760 Pazarlama
-- Satış ve Dağıtım Giderleri altında depolama gideri. Kargodan ayrı tutulur;
-- kargo platform marjının içinde, depo işletme gideridir.
INSERT INTO fin_categories (id, name, kind, sort) VALUES
    ('depo', 'Depolama / Ara depo hizmeti', 'out', 11)
ON CONFLICT (id) DO NOTHING;

-- Vergiler ve maaş ayrı kategoriler (2026-12-13, kullanıcı kararı): her ödeme kendi
-- kategorisinde. Net maaş çalışana; SGK / sosyal sigorta (TR SGK, DE Krankenkasse,
-- Rentenversicherung); stopaj (TR G.STOPAJ, DE Lohnsteuer); KDV1 (aylık KDV, DE USt);
-- KDV2 (tevkifat); kurumlar / geçici vergi (TR, ABD IRS, DE KöSt); kalan vergi ve harçlar
-- (damga, Kfz-Steuer, franchise tax) 'vergi'de. GmbH'nin Finanzamt ödemesi Lohnsteuer ile
-- üç aylık KöSt'ü tek havalede öder: Lohnsteuer ağır bastığı için stopaj.
INSERT INTO fin_categories (id, name, kind, sort) VALUES
    ('sgk', 'SGK / Sosyal sigorta primi', 'out', 12),
    ('stopaj', 'Stopaj (maaş gelir vergisi)', 'out', 12),
    ('kdv1', 'KDV1 (aylık KDV)', 'out', 13),
    ('kdv2', 'KDV2 (tevkifat)', 'out', 13),
    ('kurumlar', 'Kurumlar / geçici vergi', 'out', 13)
ON CONFLICT (id) DO NOTHING;
UPDATE fin_categories SET name = 'Net maaş' WHERE id = 'maas';
UPDATE fin_categories SET name = 'Diğer vergi ve harçlar' WHERE id = 'vergi';

UPDATE fin_category_rules SET category_id = 'kurumlar'
WHERE category_id = 'vergi' AND pattern IN ('internal revenue service', 'irs usataxpymt');
UPDATE fin_category_rules SET category_id = 'sgk'
WHERE category_id = 'maas' AND pattern IN ('sgk', 'sgk borc odemesi', 'dak-gesundheit');

INSERT INTO fin_category_rules (direction, match_type, pattern, category_id, source)
SELECT 'out', 'contains', v.pattern, v.category_id, 'system'
FROM (VALUES
    ('kdv gercek', 'kdv1'), ('ums.st', 'kdv1'), ('umsatzsteuer', 'kdv1'),
    ('kdv tevkifat', 'kdv2'),
    ('g.stopaj', 'stopaj'), ('lohnst', 'stopaj'),
    ('kur.gec', 'kurumlar'), ('kurumlar v', 'kurumlar'), ('paid to irs', 'kurumlar'),
    ('korperschaftsteuer', 'kurumlar'),
    ('sgk islem ucreti', 'banka'),
    ('krankenkasse', 'sgk'), ('salus bkk', 'sgk'), ('dak-gesundheit', 'sgk'),
    ('knappschaft', 'sgk'), ('rentenversicherung', 'sgk'),
    ('kfz-steuer', 'vergi')
) AS v(pattern, category_id)
ON CONFLICT DO NOTHING;

-- Geçmiş hareketler: vergi / maaş kategorisindekiler ve kategorisiz kalanlar ayrılır
WITH t AS (
    SELECT id, category_id, user_edited_at, counterparty_company_id,
           description || ' ' || coalesce(counterparty, '') AS x
    FROM fin_transactions WHERE amount < 0
), m AS (
    SELECT id, CASE
        WHEN x ~* 'kdv tevk' THEN 'kdv2'
        WHEN x ~* 'kdv ger|ums\.st|umsatzsteuer' THEN 'kdv1'
        WHEN x ~* 'g\.stopaj|lohnst' THEN 'stopaj'
        WHEN x ~* 'kur\.ge|kurumlar v|internal revenue service|irs usataxpymt|paid to irs|rperschaftsteuer' THEN 'kurumlar'
        WHEN x ~* 'sgk \S*lem' THEN 'banka'
        WHEN x ~* 'sgk bor|sicil no|dak-gesundheit|salus bkk|knappschaft|rentenversicherung|krankenkasse' THEN 'sgk'
        WHEN x ~* 'kfz-steuer' THEN 'vergi'
    END AS cat
    FROM t
    WHERE counterparty_company_id IS NULL
      AND (category_id IN ('vergi', 'maas') OR (category_id IS NULL AND user_edited_at IS NULL))
)
UPDATE fin_transactions f SET category_id = m.cat
FROM m WHERE f.id = m.id AND m.cat IS NOT NULL AND f.category_id IS DISTINCT FROM m.cat;

-- Elle bilanço satırı kapandı (alacak tahsil edildi, borç ödendi): closed_on'dan sonra biten
-- haftalara ve anlık bilançoya kopyalanmaz; önceki haftalar olduğu gibi kalır.
CREATE TABLE IF NOT EXISTS fin_manual_closures (
    company_id text NOT NULL,
    label      text NOT NULL,
    closed_on  date NOT NULL,
    closed_by  text,
    created_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (company_id, label)
);
ALTER TABLE fin_manual_closures ENABLE ROW LEVEL SECURITY;

-- Gözcü: tutarlılık denetiminin sorunları (pusula/gozcu.py). Anahtar başına tek satır;
-- görülmeyen sorun resolved_at alır, yeniden görülürse açılır ve yeniden bildirilir.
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
