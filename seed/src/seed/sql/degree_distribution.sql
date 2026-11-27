-- Connections per user (users.connection_count) plus the share of private profiles.
SELECT
    min(connection_count)                                          AS min,
    percentile_disc(0.5)  WITHIN GROUP (ORDER BY connection_count) AS p50,
    percentile_disc(0.9)  WITHIN GROUP (ORDER BY connection_count) AS p90,
    percentile_disc(0.99) WITHIN GROUP (ORDER BY connection_count) AS p99,
    max(connection_count)                                          AS max,
    round(avg(connection_count), 1)                                AS mean,
    count(*) FILTER (WHERE connection_count > 1500)                AS over_1500,
    round(100.0 * avg(is_private::int), 2)                         AS private_pct
FROM users;
