-- Row count for every table, as one row.
SELECT
    (SELECT count(*) FROM cities)      AS cities,
    (SELECT count(*) FROM companies)   AS companies,
    (SELECT count(*) FROM schools)     AS schools,
    (SELECT count(*) FROM users)       AS users,
    (SELECT count(*) FROM connections) AS connections,
    (SELECT count(*) FROM blocks)      AS blocks,
    (SELECT count(*) FROM outbox)      AS outbox;
