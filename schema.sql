SET statement_timeout = 0;
SET lock_timeout = 0;
SET idle_in_transaction_session_timeout = 0;
SET client_encoding = 'UTF8';
SET standard_conforming_strings = on;
SELECT pg_catalog.set_config('search_path', '', false);
SET check_function_bodies = false;
SET xmloption = content;
SET client_min_messages = warning;
SET row_security = off;

ALTER SCHEMA public OWNER TO wordbomb;
COMMENT ON SCHEMA public IS '';

SET default_tablespace = '';
SET default_table_access_method = heap;

-- scheduled channel settings
CREATE TABLE public.channel (
    channel_id bigint NOT NULL,
    enabled boolean DEFAULT true,
    schedule_interval integer DEFAULT 3600,
    seconds smallint DEFAULT 8,
    do_lock boolean DEFAULT false,
    msg text DEFAULT '',
    signed_up bigint[] DEFAULT '{}'
);

ALTER TABLE public.channel OWNER TO wordbomb;
ALTER TABLE ONLY public.channel ADD CONSTRAINT channel_pkey PRIMARY KEY (channel_id);

-- profile data
CREATE TABLE public.profile (
    id integer NOT NULL,
    user_id bigint NOT NULL,
    guild_id bigint NOT NULL,
    inklets integer DEFAULT 0,
    answers integer DEFAULT 0,
    games integer DEFAULT 0,
    wins integer DEFAULT 0,
    achievements jsonb DEFAULT '[]'
);

ALTER TABLE public.profile OWNER TO wordbomb;
CREATE SEQUENCE public.profile_id_seq AS integer START WITH 1 INCREMENT BY 1 NO MINVALUE NO MAXVALUE CACHE 1;
ALTER TABLE public.profile_id_seq OWNER TO wordbomb;
ALTER SEQUENCE public.profile_id_seq OWNED BY public.profile.id;
ALTER TABLE ONLY public.profile ALTER COLUMN id SET DEFAULT nextval('public.profile_id_seq'::regclass);
ALTER TABLE ONLY public.profile ADD CONSTRAINT profile_pkey PRIMARY KEY (id);
CREATE UNIQUE INDEX profile_user_id_guild_id ON public.profile USING btree (user_id, guild_id);

-- vote state
CREATE TABLE public."user" (
    user_id bigint NOT NULL,
    last_vote_time bigint DEFAULT 0
);

ALTER TABLE public."user" OWNER TO wordbomb;
ALTER TABLE ONLY public."user" ADD CONSTRAINT user_pkey PRIMARY KEY (user_id);

REVOKE USAGE ON SCHEMA public FROM PUBLIC;
