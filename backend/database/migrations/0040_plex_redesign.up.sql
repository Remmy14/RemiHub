CREATE TABLE public.plex_v2_submissions (
    id uuid PRIMARY KEY,

    library text NOT NULL
        CHECK (library IN ('Movies', 'TV', 'Concerts')),

    name text NOT NULL,
    urls text[] NOT NULL CHECK (cardinality(urls) > 0),
    staging_path text NOT NULL UNIQUE,

    jd2_job_id bigint UNIQUE CHECK (jd2_job_id > 0),

    submission_outcome text NOT NULL DEFAULT 'pending'
        CHECK (
            submission_outcome IN (
                'pending',
                'succeeded',
                'failed',
                'unknown'
            )
        ),

    submission_message text NOT NULL DEFAULT '',

    known_download_ids bigint[] NOT NULL DEFAULT '{}',
    contains_archives boolean NOT NULL DEFAULT false,

    archive_media_paths text[] CHECK (
        archive_media_paths IS NULL
        OR (
            contains_archives
            AND cardinality(archive_media_paths) > 0
        )
    ),

    created_at timestamptz NOT NULL DEFAULT CURRENT_TIMESTAMP,
    completed_at timestamptz,
    jd2_removed_at timestamptz,

    CHECK (
        submission_outcome <> 'succeeded'
        OR jd2_job_id IS NOT NULL
    ),

    CHECK (
        jd2_removed_at IS NULL
        OR completed_at IS NOT NULL
    )
);

CREATE INDEX plex_v2_submissions_active_idx
    ON public.plex_v2_submissions (created_at, id)
    WHERE completed_at IS NULL;


CREATE TABLE public.plex_v2_placements (
    receipt_id text PRIMARY KEY
        CHECK (receipt_id ~ '^[0-9a-f]{64}$'),

    submission_id uuid
        REFERENCES public.plex_v2_submissions(id),

    library text NOT NULL
        CHECK (library IN ('Movies', 'TV', 'Concerts')),

    source_path text NOT NULL,
    destination_path text NOT NULL,

    size_bytes bigint NOT NULL CHECK (size_bytes > 0),

    sha256 text NOT NULL
        CHECK (sha256 ~ '^[0-9a-f]{64}$'),

    source_fingerprint jsonb NOT NULL,

    replaced_existing boolean NOT NULL,
    reused_existing boolean NOT NULL,

    recorded_at timestamptz NOT NULL DEFAULT CURRENT_TIMESTAMP,

    CHECK (source_path <> destination_path),

    CHECK (
        NOT (replaced_existing AND reused_existing)
    )
);

CREATE INDEX plex_v2_placements_submission_idx
    ON public.plex_v2_placements (submission_id);

CREATE INDEX plex_v2_placements_recorded_idx
    ON public.plex_v2_placements (recorded_at DESC);


CREATE TABLE public.plex_v2_jd2_history (
    jd2_link_id bigint PRIMARY KEY CHECK (jd2_link_id > 0),

    submission_id uuid
        REFERENCES public.plex_v2_submissions(id),

    jd2_job_id bigint,
    jd2_package_id bigint,

    name text NOT NULL,

    download_record jsonb NOT NULL,

    archived_at timestamptz NOT NULL DEFAULT CURRENT_TIMESTAMP,
    removal_confirmed_at timestamptz
);

CREATE INDEX plex_v2_jd2_history_submission_idx
    ON public.plex_v2_jd2_history (submission_id);

CREATE INDEX plex_v2_jd2_history_package_idx
    ON public.plex_v2_jd2_history (jd2_package_id);
