-- schema_v123.sql -- แชทลูกค้า: AI customer support on the วารีเทพ LINE OA (app/line_oa.py, owner 17 Dec 2026). Idempotent.
--
-- A separate LINE channel from the NongTick group recorder (app/line_log.py, line_messages): that one never sends; this one answers
-- customers who write to the company's Official Account, only from the owner's own answer list, and asks the owner everything else.
--
--   oa_settings   key / value: bot_on (the whole bot), notify_user_id (the owner's WORK LINE, linked with a code; nudges go there,
--                 daytime only), link_code (the code shown on the page, good for 30 minutes).
--   oa_customers  one row a LINE user who wrote to the OA: name, the phone they gave, bot_on (off = the owner chats himself), when.
--   oa_messages   every message both ways: in (customer), bot, owner (sent from IceBox), note (system lines). Location messages keep
--                 lat / lng. raw = LINE's event (in only).
--   oa_kb         คลังคำตอบ: what the bot may say. Owner-written only (seed, the page, or an answer he ticked to keep). Never deleted:
--                 active false = the bot no longer uses it.
--   oa_asks       what waits for the owner: question (the bot could not answer), order (event delivery), route (a new รถสาย
--                 customer). status open -> answered / confirmed / declined / dismissed. order = the details the bot took down
--                 (pending until the owner confirms: the bot never confirms). near = the รถสาย whose GPS route passes the customer's
--                 pin (app/gps_near.py), for the owner only.
--   oa_log        every owner change (answer list edits, switches, answers sent), before / after.
-- New tables: row-level security on, no policies (only the server's service key reads them); listed in app/backup.py.
-- ---------------------------------------------------------------------------
create table if not exists oa_settings (
    key   text primary key,
    value jsonb not null default 'null'
);

create table if not exists oa_customers (
    user_id      text primary key,
    display_name text,
    phone        text,
    bot_on       boolean not null default true,
    followed     boolean not null default true,
    first_at     timestamptz not null default now(),
    last_at      timestamptz not null default now()
);

create table if not exists oa_messages (
    id              bigserial primary key,
    user_id         text not null,
    direction       text not null check (direction in ('in', 'bot', 'owner', 'note')),
    kind            text not null default 'text',
    text            text,
    lat             double precision,
    lng             double precision,
    line_message_id text unique,
    sent_ok         boolean,
    at              timestamptz not null default now(),
    raw             jsonb
);
create index if not exists oa_messages_user_at on oa_messages (user_id, id desc);

create table if not exists oa_kb (
    id         bigserial primary key,
    question   text not null,
    answer     text not null,
    active     boolean not null default true,
    uses       int not null default 0,
    source     text not null default 'owner' check (source in ('seed', 'owner', 'answer')),
    created_at timestamptz not null default now(),
    updated_at timestamptz not null default now()
);

create table if not exists oa_asks (
    id          bigserial primary key,
    user_id     text not null,
    kind        text not null check (kind in ('question', 'order', 'route')),
    question    text not null default '',
    status      text not null default 'open' check (status in ('open', 'answered', 'confirmed', 'declined', 'dismissed')),
    order_info  jsonb,
    near        jsonb,
    answer      text,
    kb_id       bigint references oa_kb (id),
    created_at  timestamptz not null default now(),
    updated_at  timestamptz not null default now(),
    closed_at   timestamptz,
    notified_at timestamptz
);
create index if not exists oa_asks_open on oa_asks (status, id desc);

create table if not exists oa_log (
    id     bigserial primary key,
    at     timestamptz not null default now(),
    what   text not null,
    ref    text,
    before jsonb,
    after  jsonb
);

alter table oa_settings enable row level security;
alter table oa_customers enable row level security;
alter table oa_messages enable row level security;
alter table oa_kb enable row level security;
alter table oa_asks enable row level security;
alter table oa_log enable row level security;

insert into oa_settings (key, value) values ('bot_on', 'true') on conflict (key) do nothing;

-- คลังคำตอบ to start with: what the owner said on 17 Dec 2026. He edits it on the page.
insert into oa_kb (question, answer, source)
select q, a, 'seed' from (values
    ('ราคาซื้อเองที่หน้าโรง', 'หลอดใหญ่ 45 บาท หลอดบด 50 บาท หลอดเล็ก 55 บาท ต่อกระสอบ ราคาเดียวกันทั้งสาขาสระบุรีและแก่งคอย'),
    ('ราคางานอีเวนต์ (เราส่งให้)', '50 บาทต่อกระสอบ ทุกชนิด ขั้นต่ำ 10 กระสอบ ส่งฟรี ไม่มีค่าเช่าหรือมัดจำถัง'),
    ('ลูกค้าประจำ อยากให้รถสายมาส่งทุกวัน', 'ราคาขึ้นอยู่กับพื้นที่ ไม่มีขั้นต่ำ ขอตำแหน่งร้าน เบอร์โทร และจำนวนที่ใช้ต่อวัน แล้วจะตรวจสอบรถสายที่ผ่านแถวนั้นและติดต่อกลับ'),
    ('ส่งถึงพื้นที่นี้ไหม', 'ขอตำแหน่ง (ส่งโลเคชันใน LINE) แล้วจะตรวจสอบและติดต่อกลับ'),
    ('หน้าโรงเปิดกี่โมง / อยู่ที่ไหน', 'เปิด 24 ชั่วโมง สาขาสระบุรี 72/9 หมู่ 8 ต.ตลิ่งชัน อ.เมือง จ.สระบุรี สาขาแก่งคอย 150 หมู่ 8 ต.บ้านป่า อ.แก่งคอย จ.สระบุรี'),
    ('กระสอบละกี่กิโล', 'ประมาณ 25 กิโลกรัม'),
    ('ขอเบอร์โทร', 'ไม่ให้เบอร์ ขอเบอร์ลูกค้าไว้ แล้วจะติดต่อกลับ'),
    ('สั่งงานอีเวนต์ต้องบอกอะไรบ้าง', 'ชื่อ เบอร์โทร วันและเวลาที่ต้องการ ที่ส่ง (ส่งโลเคชันได้) ชนิดและจำนวนกระสอบ'),
    ('มีน้ำแข็งแห้ง / น้ำแข็งชนิดอื่นไหม', 'น้ำแข็งแห้งไม่มีขาย มีหลอดใหญ่ หลอดบด และหลอดเล็ก')
) as s(q, a)
where not exists (select 1 from oa_kb);
