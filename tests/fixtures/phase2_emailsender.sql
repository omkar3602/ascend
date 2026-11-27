CREATE TABLE companies (
	id INTEGER NOT NULL, 
	name VARCHAR(255) NOT NULL, 
	normalized_name VARCHAR(255) NOT NULL, 
	domain VARCHAR(255), 
	careers_url TEXT, 
	created_at DATETIME NOT NULL, 
	updated_at DATETIME NOT NULL, 
	PRIMARY KEY (id)
);
CREATE INDEX ix_companies_domain ON companies (domain);
CREATE UNIQUE INDEX ix_companies_normalized_name ON companies (normalized_name);
CREATE TABLE search_runs (
	id INTEGER NOT NULL, 
	company_id INTEGER NOT NULL, 
	kind VARCHAR(16) NOT NULL, 
	query_text VARCHAR(255) NOT NULL, 
	status VARCHAR(24) NOT NULL, 
	started_at DATETIME NOT NULL, 
	finished_at DATETIME, 
	contacts_found INTEGER NOT NULL, 
	emails_found INTEGER NOT NULL, 
	openings_found INTEGER NOT NULL, 
	drafts_created INTEGER NOT NULL, 
	error_message TEXT, 
	step_log TEXT, 
	PRIMARY KEY (id), 
	FOREIGN KEY(company_id) REFERENCES companies (id)
);
CREATE INDEX ix_search_runs_company_id ON search_runs (company_id);
CREATE INDEX ix_search_runs_status ON search_runs (status);
CREATE TABLE contacts (
	id INTEGER NOT NULL, 
	company_id INTEGER NOT NULL, 
	first_surfaced_run_id INTEGER NOT NULL, 
	dedupe_key VARCHAR(320) NOT NULL, 
	first_name VARCHAR(120), 
	last_name VARCHAR(120), 
	full_name VARCHAR(255), 
	title VARCHAR(255), 
	linkedin_url TEXT, 
	email VARCHAR(320), 
	email_source VARCHAR(20), 
	email_status VARCHAR(30), 
	created_at DATETIME NOT NULL, 
	stage VARCHAR(20) DEFAULT 'reach' NOT NULL, 
	via VARCHAR(10), 
	reached_out_by VARCHAR(10) DEFAULT 'you' NOT NULL, 
	follow_up_on DATE, 
	last_contact_at DATETIME, 
	stage_changed_at DATETIME, 
	PRIMARY KEY (id), 
	CONSTRAINT uq_contact_company_dedupe_key UNIQUE (company_id, dedupe_key), 
	FOREIGN KEY(company_id) REFERENCES companies (id), 
	FOREIGN KEY(first_surfaced_run_id) REFERENCES search_runs (id)
);
CREATE INDEX ix_contacts_stage ON contacts (stage);
CREATE INDEX ix_contacts_company_id ON contacts (company_id);
CREATE INDEX ix_contacts_email ON contacts (email);
CREATE TABLE job_openings (
	id INTEGER NOT NULL, 
	search_run_id INTEGER, 
	company_id INTEGER NOT NULL, 
	source VARCHAR(20) NOT NULL, 
	title VARCHAR(500) NOT NULL, 
	url TEXT, 
	location VARCHAR(255), 
	description_snippet TEXT, 
	source_board VARCHAR(100), 
	created_at DATETIME NOT NULL, 
	PRIMARY KEY (id), 
	FOREIGN KEY(search_run_id) REFERENCES search_runs (id), 
	FOREIGN KEY(company_id) REFERENCES companies (id)
);
CREATE INDEX ix_job_openings_company_id ON job_openings (company_id);
CREATE INDEX ix_job_openings_search_run_id ON job_openings (search_run_id);
CREATE TABLE lead_activities (
	id INTEGER NOT NULL, 
	contact_id INTEGER NOT NULL, 
	kind VARCHAR(10) NOT NULL, 
	channel VARCHAR(10), 
	happened_at DATETIME NOT NULL, 
	text TEXT NOT NULL, 
	created_at DATETIME NOT NULL, 
	PRIMARY KEY (id), 
	FOREIGN KEY(contact_id) REFERENCES contacts (id)
);
CREATE INDEX ix_lead_activities_contact_id ON lead_activities (contact_id);
CREATE TABLE alembic_version (
	version_num VARCHAR(32) NOT NULL, 
	CONSTRAINT alembic_version_pkc PRIMARY KEY (version_num)
);
CREATE TABLE discovery_runs (
	id INTEGER NOT NULL, 
	day DATE NOT NULL, 
	filename VARCHAR(255) NOT NULL, 
	rows_added INTEGER NOT NULL, 
	created_at DATETIME NOT NULL, 
	PRIMARY KEY (id)
);
CREATE INDEX ix_discovery_runs_day ON discovery_runs (day);
CREATE TABLE candidates (
	id INTEGER NOT NULL, 
	run_id INTEGER NOT NULL, 
	day DATE NOT NULL, 
	company VARCHAR(255) NOT NULL, 
	opening_title VARCHAR(500), 
	opening_url TEXT, 
	name VARCHAR(255), 
	person_title VARCHAR(255), 
	email VARCHAR(320), 
	linkedin_url TEXT, 
	dedupe_key VARCHAR(1000) NOT NULL, 
	status VARCHAR(10) NOT NULL, 
	decided_at DATETIME, 
	company_id INTEGER, 
	contact_id INTEGER, 
	created_at DATETIME NOT NULL, 
	PRIMARY KEY (id), 
	FOREIGN KEY(company_id) REFERENCES companies (id), 
	FOREIGN KEY(contact_id) REFERENCES contacts (id), 
	FOREIGN KEY(run_id) REFERENCES discovery_runs (id), 
	CONSTRAINT uq_candidate_day_dedupe_key UNIQUE (day, dedupe_key)
);
CREATE INDEX ix_candidates_day ON candidates (day);
CREATE INDEX ix_candidates_run_id ON candidates (run_id);
CREATE INDEX ix_candidates_status ON candidates (status);
