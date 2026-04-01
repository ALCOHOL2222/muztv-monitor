create table if not exists artists (
    id bigserial primary key,
    name text not null unique,
    aliases jsonb not null default '[]'::jsonb,
    is_active boolean not null default true,
    created_at timestamptz not null default now()
);

create table if not exists mentions (
    id bigserial primary key,
    source text not null,
    source_post_id text not null,
    artist_name text not null,
    matched_alias text,
    url text not null,
    title text,
    body text,
    published_at timestamptz,
    likes integer not null default 0,
    comments integer not null default 0,
    reposts integer not null default 0,
    views integer not null default 0,
    erv_percent numeric(10,2) not null default 0,
    raw_payload jsonb,
    collected_at timestamptz not null default now(),
    unique (source, source_post_id, artist_name)
);

create index if not exists idx_mentions_artist_name on mentions (artist_name);
create index if not exists idx_mentions_source on mentions (source);
create index if not exists idx_mentions_published_at on mentions (published_at desc);
create index if not exists idx_mentions_url on mentions (url);
