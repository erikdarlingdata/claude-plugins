# Correlated columns need extended statistics: evidence

The card: [Correlated columns need extended statistics](../cards/correlated-columns-need-extended-statistics.md)

A million addresses, with zip codes that follow cities exactly:

```sql
CREATE TABLE
    public.addresses
(
    id integer PRIMARY KEY,
    city text NOT NULL,
    zip text NOT NULL,
    filler char(100) NOT NULL DEFAULT 'x'
);

INSERT INTO
    public.addresses
SELECT
    g.i,
    'city ' || (g.i % 1000),
    'zip ' || (g.i % 1000)
FROM GENERATE_SERIES(1, 1000000) AS g(i);

CREATE INDEX
    addresses_city
ON public.addresses
    (city);

VACUUM ANALYZE public.addresses;

EXPLAIN (ANALYZE, TIMING OFF)
SELECT
    a.id
FROM public.addresses AS a
WHERE a.city = 'city 7'
AND   a.zip = 'zip 7';
```

The Bitmap Heap Scan says `rows=1` in its estimate and `rows=1000.00` in its actuals. Then:

```sql
CREATE STATISTICS
    addresses_city_zip (dependencies, ndistinct)
ON
    city,
    zip
FROM public.addresses;

ANALYZE public.addresses;

/*Run the EXPLAIN again*/
```

The estimate came back at about 990 rows. To see what was measured:

```sql
SELECT
    s.statistics_name,
    s.dependencies,
    s.n_distinct
FROM pg_stats_ext AS s
WHERE s.statistics_name = 'addresses_city_zip';
```

```sql
DROP TABLE public.addresses; /*If you're following along*/
```
