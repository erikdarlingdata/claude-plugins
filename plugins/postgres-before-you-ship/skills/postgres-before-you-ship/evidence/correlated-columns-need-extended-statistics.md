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
(
    id,
    city,
    zip
)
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

The Bitmap Heap Scan says `rows=1` in its estimate and `rows=1000.00` in its actuals. Grouping by both columns has the same problem. There are 1,000 groups, and the estimate was 100,000, a HashAggregate over a Seq Scan:

```sql
EXPLAIN (ANALYZE)
SELECT
    a.city,
    a.zip,
    COUNT(*) AS addresses
FROM public.addresses AS a
GROUP BY
    a.city,
    a.zip;
```

Joining the filtered addresses to 200,000 deliveries carries the bad estimate up into the join:

```sql
CREATE TABLE
    public.deliveries
(
    id integer PRIMARY KEY,
    address_id integer NOT NULL,
    delivered timestamp NOT NULL
);

INSERT INTO
    public.deliveries
(
    id,
    address_id,
    delivered
)
SELECT
    g.i,
    (g.i * 7) % 1000000 + 1,
    CAST('2024-01-01' AS timestamp) + MAKE_INTERVAL(mins => g.i)
FROM GENERATE_SERIES(1, 200000) AS g(i);

VACUUM ANALYZE public.deliveries;

EXPLAIN (ANALYZE, TIMING OFF)
SELECT
    COUNT(*) AS deliveries
FROM public.addresses AS a
JOIN public.deliveries AS d
    ON d.address_id = a.id
WHERE a.city = 'city 7'
AND   a.zip = 'zip 7';
```

The Hash Join was estimated at 1 row and returned 200. Then:

```sql
CREATE STATISTICS
    addresses_city_zip (dependencies, ndistinct)
ON
    city,
    zip
FROM public.addresses;

ANALYZE public.addresses;

/*Run the three EXPLAINs again*/
```

The filter's estimate came back at 992 to 997 rows, depending on the sample `ANALYZE` took. The grouping was estimated at 1,000 groups, which got a parallel plan, a Finalize GroupAggregate over a Partial HashAggregate. It ran in 116 to 127 ms instead of 171 to 196. The join kept the same Hash Join and only its estimate changed, from 1 row to 199 for the 200 it returned. To see what was measured:

```sql
SELECT
    s.statistics_name,
    s.dependencies,
    s.n_distinct
FROM pg_stats_ext AS s
WHERE s.statistics_name = 'addresses_city_zip';
```

Asking for every kind at once is the backfire. With `mcv` added, the filter's estimate went back to 1 row on both **Postgres 19** and **18**:

```sql
DROP STATISTICS public.addresses_city_zip;

CREATE STATISTICS
    addresses_city_zip (dependencies, ndistinct, mcv)
ON
    city,
    zip
FROM public.addresses;

ANALYZE public.addresses;

EXPLAIN (ANALYZE, TIMING OFF)
SELECT
    a.id
FROM public.addresses AS a
WHERE a.city = 'city 7'
AND   a.zip = 'zip 7';
```

The `mcv` list kept the 100 most common combinations, `city 7` and `zip 7` wasn't one of them, and Postgres used the list instead of the dependency.

```sql
DROP TABLE public.deliveries; /*If you're following along*/

DROP TABLE public.addresses;
```
