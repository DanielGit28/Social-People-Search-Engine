-- How many users share each deliberately duplicated name.
-- params: names (text[])
-- psql:   replace %(names)s with ARRAY['María Rodríguez', 'José Fernández']
SELECT full_name AS name, count(*) AS users
FROM users
WHERE full_name = ANY(%(names)s)
GROUP BY full_name
ORDER BY users DESC, name;
