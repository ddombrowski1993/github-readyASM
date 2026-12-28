-- Additive, re-runnable. Install after the React session and turnover migrations.
create table if not exists public.fa_settings (
 id boolean primary key default true check(id), external boolean not null default false
);
insert into public.fa_settings default values on conflict do nothing;
-- Restricted identities are never app_users. Their negative IDs are disjoint from website IDs.
create table if not exists public.fa_members (
 id integer generated always as identity (increment by -1 start with -1) primary key check(id<0),
 login text unique not null, name text not null, password_hash text not null, area_id int not null,
 employee int, team text not null default '', service text not null default '',
 creator boolean not null default false, active boolean not null default true
);
create unique index if not exists fa_employee on public.fa_members(area_id,employee) where active;
create table if not exists public.fa_sessions (
 digest text primary key, member int references public.fa_members, expires timestamptz not null
);
create table if not exists public.fa_forms (
 id text primary key, owner int not null, draft jsonb not null, revision int not null default 1,
 version int not null default 0, dirty boolean not null default true, template boolean not null default false,
 approved boolean not null default false, status text not null default 'draft'
 check(status in ('draft','published','closed','archived')), updated_at timestamptz not null default now()
);
alter table public.fa_forms add column if not exists last_save text;
create index if not exists fa_own on public.fa_forms(owner,updated_at desc);
create table if not exists public.fa_versions (
 form_id text references public.fa_forms, version int, doc jsonb not null,
 author text not null default '', summary text not null default '', published_at timestamptz not null default now(),
 primary key(form_id,version)
);
create table if not exists public.fa_grants (
 form_id text references public.fa_forms, user_id int, rights text[] not null,
 regional boolean not null default false, primary key(form_id,user_id)
);
create index if not exists fa_granted on public.fa_grants(user_id,form_id);
create table if not exists public.fa_links (
 id text primary key, form_id text not null, version int not null, digest text unique not null,
 audience text not null check(audience in ('anyone','authenticated','selected')),
 recipient text not null default '', expires timestamptz, active boolean not null default true,
 settings jsonb not null, created_at timestamptz not null default now(),
 foreign key(form_id,version) references public.fa_versions
);
create index if not exists fa_link_form on public.fa_links(form_id);
create table if not exists public.fa_assignments (
 id text primary key, form_id text not null, version int not null, user_id int not null,
 respondent text not null, period text not null, due date, store text not null, area_id int not null,
 info jsonb not null, status text not null default 'open', starts date, closes date, responsibility text not null,
 foreign key(form_id,version) references public.fa_versions, unique(form_id,period,responsibility)
);
create index if not exists fa_inbox on public.fa_assignments(user_id,status,due);
create index if not exists fa_area on public.fa_assignments(form_id,version,area_id);
create table if not exists public.fa_responses (
 id text primary key, form_id text not null, version int not null, user_id int, respondent text not null,
 assignment_id text references public.fa_assignments, link_id text references public.fa_links,
 status text not null default 'draft' check(status in ('draft','submitted')), attempt int not null,
 data jsonb not null default '{}', created_at timestamptz not null default now(),
 updated_at timestamptz not null default now(), submitted_at timestamptz, revision int not null default 0,
 participant text not null, receipt text, request_id text, identity jsonb not null default '{}',
 foreign key(form_id,version) references public.fa_versions
);
alter table public.fa_responses add column if not exists superseded boolean not null default false;
create index if not exists fa_counts on public.fa_responses(form_id,status,version);
create index if not exists fa_participant on public.fa_responses(form_id,participant);
create index if not exists fa_job on public.fa_responses(assignment_id);
create index if not exists fa_person on public.fa_responses(user_id,status);
create index if not exists fa_invitation on public.fa_responses(link_id,status);
create table if not exists public.fa_edits (
 response_id text references public.fa_responses, revision int, snapshot jsonb not null, changed_at timestamptz default now(),
 primary key(response_id,revision)
);
create table if not exists public.fa_files (
 id text primary key, response_id text references public.fa_responses, name text not null, mime text not null,
 content bytea not null, created_at timestamptz not null default now(), attached boolean not null default false
);
create index if not exists fa_evidence on public.fa_files(response_id);
create table if not exists public.fa_turnover (
 area_id int, survey uuid, member int references public.fa_members, download boolean not null default false,
 primary key(area_id,survey,member)
);
create table if not exists public.fa_followups(
 response_id text primary key references public.fa_responses, area_id int not null, followup_id int not null
);

-- Opt-in plans use an explicit, bounded set of areas. Reconciliation is a
-- deliberate action by the original issuer with current assignment privileges.
create table if not exists public.fa_membership (
 id text primary key, form_id text not null, issuer int not null, version int not null,
 settings jsonb not null, created_at timestamptz not null default now(),
 foreign key(form_id,version) references public.fa_versions
);
create index if not exists fa_membership_issuer on public.fa_membership(form_id,issuer);
create index if not exists fa_membership_jobs on public.fa_assignments(form_id,(info->>'membership'))
 where info ? 'membership';
create table if not exists public.fa_membership_history (
 assignment_id text primary key, membership text references public.fa_membership,
 retired_at timestamptz not null default now(), snapshot jsonb not null
);

-- A published form is still private until its owner opts into the internal folder.
-- Promotion pins the reviewed questionnaire. Editing a draft never changes either listing.
alter table public.fa_forms
 add column if not exists shared_version integer,
 add column if not exists approved_version integer,
 add column if not exists nominated boolean not null default false,
 add column if not exists locked boolean not null default false,
 add column if not exists admin_editors integer[] not null default '{}',
 add column if not exists policy_revision integer not null default 0;
-- Keep the published snapshot of previously administrator-approved templates.
update public.fa_forms set approved_version=version
 where approved and template and version>0 and approved_version is null;
update public.fa_forms set approved=false where approved and approved_version is null;
create index if not exists fa_folder on public.fa_forms(shared_version) where shared_version is not null;
create index if not exists fa_official on public.fa_forms(approved_version) where approved_version is not null;
create index if not exists fa_editors on public.fa_forms using gin(admin_editors);
create table if not exists public.fa_catalog_events (
 id bigint generated always as identity primary key, form_id text not null references public.fa_forms,
 version integer, actor integer not null, operation text not null, happened_at timestamptz not null default now(),
 details jsonb not null default '{}',
 foreign key(form_id,version) references public.fa_versions(form_id,version)
);
create index if not exists fa_catalog_activity on public.fa_catalog_events(form_id,operation,version,actor);

alter table public.fa_forms
 add column if not exists creator_id integer,
 add column if not exists creator_name text,
 add column if not exists proposal jsonb not null default '{}',
 add column if not exists sharing jsonb not null default '{}',
 add column if not exists official jsonb not null default '{}',
 add column if not exists rules jsonb not null default '{}',
 add column if not exists allow_copy boolean not null default true;
update public.fa_forms f set creator_id=owner,creator_name=coalesce(
 (select nullif(trim(concat(first_name,' ',last_name)),'') from public.app_users where id=f.owner),
 (select name from public.fa_members where id=f.owner),
 (select author from public.fa_versions where form_id=f.id and version=1),'Former creator')
 where creator_id is null;
update public.fa_forms set official='{"scope":"organization","mode":"template"}'
 where approved_version is not null and official='{}';
create index if not exists fa_queue on public.fa_forms(owner) where nominated;
create index if not exists fa_delegated on public.fa_forms using gin(rules);
create table if not exists public.fa_favorites (
 form_id text references public.fa_forms, actor integer, saved_at timestamptz not null default now(),
 primary key(actor,form_id)
);
create unique index if not exists fa_live_adoption on public.fa_catalog_events(form_id,version,actor)
 where operation='adopt';
create index if not exists fa_needs_review on public.fa_responses(form_id)
 where status='submitted' and (data->'flags'!='[]'::jsonb or data->'score'->'pending'!='[]'::jsonb);
