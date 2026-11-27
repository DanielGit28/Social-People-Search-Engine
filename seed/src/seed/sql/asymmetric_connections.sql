-- Connections are stored in both directions; this must always return 0.
SELECT count(*) AS asymmetric
FROM connections c
WHERE NOT EXISTS (
    SELECT 1
    FROM connections r
    WHERE r.user_id = c.other_id
      AND r.other_id = c.user_id
);
