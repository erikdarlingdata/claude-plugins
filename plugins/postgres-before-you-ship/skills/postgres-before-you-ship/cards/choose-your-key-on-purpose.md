# Choose your key on purpose

Where it sits in the chart: A table > A new table > "What's the key?" (Identity or UUID, integer or bigint)

Postgres has no clustered indexes. Every table is a heap, rows go wherever there's room, and the primary key is a separate index pointing at them. `CLUSTER` sorts a table by an index once, under a lock that blocks everything (**Postgres 19**'s `REPACK (CONCURRENTLY) ... USING INDEX` does it without blocking writes), and nothing keeps it sorted afterward. So the decision that matters is the key's type.

The good keys are narrow and arrive in order: a `bigint` identity, or a UUID whose first bits are a timestamp, like `uuidv7()` (**Postgres 18** and later). A random UUID from `gen_random_uuid()` lands on a random page of the primary key with every insert, so the whole index has to stay in memory to keep inserts fast, and it splits pages all over.

## What it costs

Nothing, for `bigint` over `integer`. Index entries are padded to 8 bytes, so a million-row primary key was 21 MB either way, and the table was 96 MB either way. A UUID is 16 bytes, so its index is bigger, and so is every foreign key that points at it.

## What it risks

`integer` tops out around 2.1 billion. If this table can plausibly see billions of rows, or an insert pattern that burns identity values on rollbacks and conflicts, start with `bigint`. Hitting the ceiling later means [the most dangerous ALTER](the-most-dangerous-alter.md) on the busiest table you own.

## How fast it works

This choice is free at `CREATE TABLE`, and that's the last time it's free. A million inserts, in batches of 10,000, took 2.1 to 2.3 seconds with a `bigint` identity, 2.7 to 2.9 with `uuidv7()`, and 4.7 to 5 with `gen_random_uuid()`. The primary keys came out at 21, 30, and 37 to 38 MB.

## When it backfires

Random UUIDs because the ids have to be generated outside the database. Generate UUIDv7 there instead: it's still unique without asking the database, and it arrives in order. And watch for a natural key that turns out not to be static, like an account number that gets renumbered when the upstream system is replaced. Every foreign key that points at it has to change with it.

## Evidence

Demo code and measurements: [evidence/choose-your-key-on-purpose.md](../evidence/choose-your-key-on-purpose.md). Open it to quote a number or run the demo.

## Reading

- [PostgreSQL documentation: UUID Functions (uuidv7)](https://www.postgresql.org/docs/current/functions-uuid.html)
- [PostgreSQL documentation: CLUSTER](https://www.postgresql.org/docs/current/sql-cluster.html)
- [PostgreSQL documentation: Identity Columns](https://www.postgresql.org/docs/current/ddl-identity-columns.html)
