"""构造真实的 v1（一凭据一评价）审查库，用于验证 v1->v2 迁移。

该 DDL 与历史发布的 user_version=1 结构一致，仅用于在隔离目录里造旧库，
不参与任何新办理逻辑。迁移只能搬运这些既有事实，不能凭空产生已核资格。
"""

SCHEMA_V1 = """
CREATE TABLE members (
    id TEXT PRIMARY KEY, organization TEXT NOT NULL, role TEXT NOT NULL,
    shop TEXT, active INTEGER NOT NULL CHECK(active IN (0,1))
);
CREATE TABLE shops (
    id TEXT PRIMARY KEY, organization TEXT NOT NULL, name TEXT NOT NULL
);
CREATE TABLE policies (revision INTEGER PRIMARY KEY, body TEXT NOT NULL, installed INTEGER NOT NULL);
CREATE TABLE deliveries (
    id TEXT PRIMARY KEY, shop TEXT NOT NULL REFERENCES shops(id), customer TEXT NOT NULL,
    service TEXT NOT NULL, completed INTEGER NOT NULL, recorded INTEGER NOT NULL,
    source TEXT NOT NULL REFERENCES members(id), state TEXT NOT NULL
);
CREATE TABLE delivery_corrections (
    id TEXT PRIMARY KEY, delivery TEXT NOT NULL REFERENCES deliveries(id),
    state TEXT NOT NULL, actor TEXT NOT NULL REFERENCES members(id), recorded INTEGER NOT NULL,
    body TEXT NOT NULL
);
CREATE TABLE reviews (
    id TEXT PRIMARY KEY, shop TEXT NOT NULL REFERENCES shops(id), delivery TEXT UNIQUE REFERENCES deliveries(id),
    customer TEXT NOT NULL, service TEXT NOT NULL, stars INTEGER NOT NULL,
    comment TEXT NOT NULL, observed INTEGER NOT NULL, recorded INTEGER NOT NULL,
    origin TEXT NOT NULL REFERENCES members(id), fingerprint TEXT NOT NULL
);
CREATE INDEX reviews_by_shop ON reviews(shop,observed,id);
CREATE TABLE assessments (
    id INTEGER PRIMARY KEY, review TEXT NOT NULL REFERENCES reviews(id), policy INTEGER NOT NULL REFERENCES policies(revision),
    checked INTEGER NOT NULL, evidence TEXT NOT NULL, digest TEXT NOT NULL
);
CREATE INDEX assessments_by_review ON assessments(review,id);
CREATE TABLE cases (
    id TEXT PRIMARY KEY, shop TEXT NOT NULL REFERENCES shops(id), opened INTEGER NOT NULL,
    opened_by TEXT NOT NULL REFERENCES members(id), purpose TEXT NOT NULL, status TEXT NOT NULL,
    policy INTEGER NOT NULL, closed INTEGER
);
CREATE TABLE case_reviews (
    case_id TEXT NOT NULL REFERENCES cases(id), review TEXT NOT NULL REFERENCES reviews(id),
    assessment INTEGER NOT NULL REFERENCES assessments(id), disposition TEXT,
    PRIMARY KEY(case_id,review)
);
CREATE TABLE case_evidence (
    id TEXT PRIMARY KEY, case_id TEXT NOT NULL REFERENCES cases(id), review TEXT NOT NULL REFERENCES reviews(id),
    author TEXT NOT NULL REFERENCES members(id), observed INTEGER NOT NULL, recorded INTEGER NOT NULL,
    kind TEXT NOT NULL, body TEXT NOT NULL, digest TEXT NOT NULL, withdrawn INTEGER,
    FOREIGN KEY(case_id,review) REFERENCES case_reviews(case_id,review)
);
CREATE INDEX evidence_by_case ON case_evidence(case_id,review,recorded,id);
CREATE TABLE case_rulings (
    case_id TEXT PRIMARY KEY REFERENCES cases(id), decided_by TEXT NOT NULL REFERENCES members(id),
    decided INTEGER NOT NULL, body TEXT NOT NULL, digest TEXT NOT NULL
);
CREATE TABLE appeals (
    id TEXT PRIMARY KEY, case_id TEXT NOT NULL REFERENCES cases(id), review TEXT NOT NULL REFERENCES reviews(id),
    opened_by TEXT NOT NULL REFERENCES members(id), opened INTEGER NOT NULL,
    reason TEXT NOT NULL, state TEXT NOT NULL, decision TEXT, decided_by TEXT REFERENCES members(id),
    decided INTEGER, basis TEXT, UNIQUE(case_id,review)
);
CREATE TABLE effects (
    review TEXT PRIMARY KEY REFERENCES reviews(id), weight INTEGER NOT NULL,
    stars INTEGER NOT NULL, reason TEXT NOT NULL, changed INTEGER NOT NULL, version INTEGER NOT NULL,
    policy INTEGER NOT NULL REFERENCES policies(revision)
);
CREATE TABLE score_events (
    seq INTEGER PRIMARY KEY, shop TEXT NOT NULL REFERENCES shops(id), review TEXT NOT NULL REFERENCES reviews(id),
    before_weight INTEGER NOT NULL, after_weight INTEGER NOT NULL, stars INTEGER NOT NULL,
    reason TEXT NOT NULL, recorded INTEGER NOT NULL, version INTEGER NOT NULL,
    policy INTEGER NOT NULL REFERENCES policies(revision), UNIQUE(review,version)
);
CREATE INDEX score_events_by_shop ON score_events(shop,seq);
CREATE INDEX score_events_by_review ON score_events(review,seq);
CREATE TABLE releases (
    id TEXT PRIMARY KEY, shop TEXT NOT NULL REFERENCES shops(id), prior TEXT,
    cursor INTEGER NOT NULL, recorded INTEGER NOT NULL, digest TEXT UNIQUE NOT NULL, body TEXT NOT NULL
);
CREATE INDEX releases_by_shop ON releases(shop,cursor,recorded);
CREATE TABLE batches (id TEXT PRIMARY KEY, actor TEXT NOT NULL, digest TEXT NOT NULL, result TEXT NOT NULL);
CREATE TABLE source_streams (
    id TEXT PRIMARY KEY, owner TEXT NOT NULL REFERENCES members(id), shop TEXT REFERENCES shops(id),
    kind TEXT NOT NULL, created INTEGER NOT NULL, closed INTEGER
);
CREATE TABLE source_versions (
    stream TEXT NOT NULL REFERENCES source_streams(id), edition INTEGER NOT NULL,
    sequence_from INTEGER NOT NULL, installed INTEGER NOT NULL, key_digest TEXT NOT NULL,
    PRIMARY KEY(stream,edition)
);
CREATE TABLE source_imports (
    stream TEXT NOT NULL REFERENCES source_streams(id), seq INTEGER NOT NULL,
    edition INTEGER NOT NULL, prior TEXT, digest TEXT NOT NULL, received INTEGER NOT NULL,
    occasion INTEGER NOT NULL, body TEXT NOT NULL, result TEXT NOT NULL,
    PRIMARY KEY(stream,seq), UNIQUE(stream,digest),
    FOREIGN KEY(stream,edition) REFERENCES source_versions(stream,edition)
);
CREATE TABLE source_reviews (
    stream TEXT NOT NULL, seq INTEGER NOT NULL, review TEXT UNIQUE NOT NULL REFERENCES reviews(id),
    PRIMARY KEY(stream,seq,review), FOREIGN KEY(stream,seq) REFERENCES source_imports(stream,seq)
);
CREATE TABLE source_deliveries (
    stream TEXT NOT NULL, seq INTEGER NOT NULL, delivery TEXT UNIQUE NOT NULL REFERENCES deliveries(id),
    PRIMARY KEY(stream,seq,delivery), FOREIGN KEY(stream,seq) REFERENCES source_imports(stream,seq)
);
CREATE TABLE reweights (
    id TEXT PRIMARY KEY, shop TEXT NOT NULL REFERENCES shops(id), policy INTEGER NOT NULL REFERENCES policies(revision),
    requested INTEGER NOT NULL, actor TEXT NOT NULL REFERENCES members(id), body TEXT NOT NULL,
    digest TEXT NOT NULL, completed INTEGER, state TEXT NOT NULL, applied_by TEXT REFERENCES members(id)
);
CREATE INDEX reweight_shop ON reweights(shop,id);
CREATE TABLE notices (
    id TEXT PRIMARY KEY, shop TEXT NOT NULL REFERENCES shops(id), release TEXT NOT NULL REFERENCES releases(id),
    old_release TEXT REFERENCES releases(id), made INTEGER NOT NULL, actor TEXT NOT NULL REFERENCES members(id),
    digest TEXT NOT NULL, body TEXT NOT NULL, UNIQUE(shop,release)
);
CREATE TABLE acknowledgments (
    notice TEXT NOT NULL REFERENCES notices(id), recipient TEXT NOT NULL REFERENCES members(id),
    at INTEGER NOT NULL, PRIMARY KEY(notice,recipient)
);
CREATE TABLE journal (
    seq INTEGER PRIMARY KEY, prior TEXT NOT NULL, record TEXT NOT NULL, digest TEXT NOT NULL
);
PRAGMA user_version=1;
"""
