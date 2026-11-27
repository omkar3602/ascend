CREATE TABLE jobs (
	id INTEGER NOT NULL, 
	source VARCHAR(50) NOT NULL, 
	external_id VARCHAR(255) NOT NULL, 
	title VARCHAR(500) NOT NULL, 
	company VARCHAR(255), 
	location VARCHAR(255), 
	work_mode VARCHAR(50), 
	posted_label VARCHAR(100), 
	tags TEXT, 
	job_url TEXT NOT NULL, 
	description TEXT, 
	status VARCHAR(20) NOT NULL, 
	status_message TEXT, 
	created_at DATETIME, 
	status_changed_at DATETIME, 
	raw_json TEXT, applied_via VARCHAR(20), "posted_at" DATETIME, "years_min" INTEGER, "sponsorship" VARCHAR(20), "match_score" INTEGER, "tsenta_job_id" VARCHAR(64), "tsenta_application_id" VARCHAR(64), 
	PRIMARY KEY (id), 
	CONSTRAINT uq_source_external_id UNIQUE (source, external_id)
);
CREATE INDEX ix_jobs_status ON jobs (status);
CREATE INDEX ix_jobs_source ON jobs (source);
CREATE TABLE push_subscriptions (
	id INTEGER NOT NULL, 
	endpoint TEXT NOT NULL, 
	p256dh TEXT NOT NULL, 
	auth TEXT NOT NULL, 
	created_at DATETIME, 
	PRIMARY KEY (id), 
	UNIQUE (endpoint)
);
CREATE INDEX ix_jobs_applied_via ON jobs (applied_via);
CREATE TABLE auto_apply_runs (
	id INTEGER NOT NULL, 
	started_at DATETIME, 
	finished_at DATETIME, 
	"trigger" VARCHAR(20), 
	dry_run BOOLEAN NOT NULL, 
	status VARCHAR(20) NOT NULL, 
	found INTEGER, 
	passed INTEGER, 
	applied INTEGER, 
	would_apply INTEGER, 
	failed INTEGER, 
	needs_you INTEGER, 
	skipped_json TEXT, 
	balance_before INTEGER, 
	balance_after INTEGER, 
	message TEXT, "median_age_min" INTEGER, 
	PRIMARY KEY (id)
);
CREATE INDEX ix_auto_apply_runs_started_at ON auto_apply_runs (started_at);
CREATE TABLE auto_apply_decisions (
	id INTEGER NOT NULL, 
	run_id INTEGER NOT NULL, 
	created_at DATETIME, 
	source VARCHAR(30), 
	title VARCHAR(500), 
	company VARCHAR(255), 
	location VARCHAR(255), 
	url TEXT, 
	match_score INTEGER, 
	job_id INTEGER, 
	tsenta_job_id VARCHAR(64), 
	verdict VARCHAR(8) NOT NULL, 
	category VARCHAR(30), 
	reason TEXT, 
	action VARCHAR(20) NOT NULL, 
	message TEXT, "posted_at" DATETIME, "age_minutes" INTEGER, 
	PRIMARY KEY (id), 
	FOREIGN KEY(run_id) REFERENCES auto_apply_runs (id)
);
CREATE INDEX ix_auto_apply_decisions_run_id ON auto_apply_decisions (run_id);
CREATE INDEX ix_auto_apply_decisions_created_at ON auto_apply_decisions (created_at);
CREATE INDEX "ix_jobs_tsenta_job_id" ON "jobs" ("tsenta_job_id");
CREATE INDEX "ix_jobs_tsenta_application_id" ON "jobs" ("tsenta_application_id");
CREATE TABLE alembic_version (
	version_num VARCHAR(32) NOT NULL, 
	CONSTRAINT alembic_version_pkc PRIMARY KEY (version_num)
);
