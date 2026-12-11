-- JDEMEBYDLET.CZ – databáze
-- Vlož celé do Supabase → SQL Editor → New query → Run

create table if not exists listings (
  id               text primary key,          -- např. 'sreality:1234567890'
  source           text not null,             -- 'sreality'
  source_id        text not null,
  url              text,
  title            text,
  disposition      text,                       -- '2+1', '3+kk', '3+1'
  area_m2          numeric,
  rent             integer,                    -- samotný nájem
  fees             integer,                    -- poplatky vytažené z inzerátu
  fees_status      text,                       -- 'znamé' | 'v ceně' | 'částečně' | 'neuvedeno'
  fees_note        text,                       -- z čeho se poplatky spočítaly
  total            integer generated always as (coalesce(rent,0) + coalesce(fees,0)) stored,
  commission       text,                       -- 'bez' | 's provizí' | 'nejasné'
  commission_amount integer,
  commission_note  text,
  seller_type      text,                       -- 'soukromník' | 'RK'
  seller_name      text,
  locality         text,
  lat              double precision,
  lon              double precision,
  balcony          boolean,
  furnished        text,
  floor            text,
  images           jsonb default '[]'::jsonb,
  description      text,
  params           jsonb default '{}'::jsonb,
  fingerprint      text,                       -- pro pozdější deduplikaci mezi portály
  first_seen       timestamptz default now(),
  last_seen        timestamptz default now(),
  active           boolean default true,
  notified         boolean default false,
  status           text default 'nový',         -- 'nový' | 'volat' | 'prohlídka' | 'ne' | 'skrýt'
  deposit          integer,                     -- kauce
  parser_version   integer default 1
);
-- pro databáze založené dřív:
alter table listings add column if not exists deposit integer;
alter table listings add column if not exists parser_version integer default 1;
alter table listings add column if not exists deposit_note text;
alter table listings add column if not exists dup_of text;   -- stejný byt na jiném portálu → id hlavního záznamu

create index if not exists listings_active_idx on listings (active, total);
create index if not exists listings_fp_idx on listings (fingerprint);

-- Hlasy a poznámky – každý z vás má vlastní řádek
create table if not exists reactions (
  listing_id  text references listings(id) on delete cascade,
  user_email  text not null,
  vote        smallint,                         -- 1 = 👍, -1 = 👎, null = nic
  note        text,
  updated_at  timestamptz default now(),
  primary key (listing_id, user_email)
);

-- Zabezpečení: data uvidí jen přihlášení uživatelé (vy dva)
alter table listings  enable row level security;
alter table reactions enable row level security;

drop policy if exists "read listings"   on listings;
drop policy if exists "update status"   on listings;
drop policy if exists "read reactions"  on reactions;
drop policy if exists "write own reactions" on reactions;
drop policy if exists "update own reactions" on reactions;

create policy "read listings"  on listings  for select to authenticated using (true);
create policy "update status"  on listings  for update to authenticated using (true) with check (true);
create policy "read reactions" on reactions for select to authenticated using (true);
create policy "write own reactions"  on reactions for insert to authenticated
  with check (user_email = auth.jwt() ->> 'email');
create policy "update own reactions" on reactions for update to authenticated
  using (user_email = auth.jwt() ->> 'email');

-- Oprávnění pro scraper (service_role) a přihlášené uživatele
grant usage on schema public to service_role, authenticated;
grant select, insert, update, delete on public.listings, public.reactions to service_role;
grant select, update on public.listings to authenticated;
grant select, insert, update on public.reactions to authenticated;
