-- Personas and special people, with company, city and degree.
-- params: handles (text[])
-- psql:   replace %(handles)s with ARRAY['ana.backend', 'newbie']
SELECT
    u.handle,
    u.full_name        AS name,
    co.name            AS company,
    ci.name            AS city,
    u.connection_count AS connections
FROM users u
JOIN companies co ON co.id = u.company_id
JOIN cities ci    ON ci.id = u.city_id
WHERE u.handle = ANY(%(handles)s)
ORDER BY u.id;
