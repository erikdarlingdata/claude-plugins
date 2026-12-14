# Raise work_mem for one role

Where it sits in the chart: A query > Closes its transactions > It reads data > A new query > "Does a sort or hash spill to disk?" (Sort Method: external merge, Batches above 1, temp files in the log)

`work_mem` is the memory one sort or one hash table can use before it writes to temporary files. It is 4 MB by default, and a plan that spills shows `Sort Method: external merge  Disk: ...` or a Hash node with `Batches` above 1. The tempting fix is to raise it in `postgresql.conf`. The better one is to find which role runs the spilling queries, and raise it for that role, in that database:

```sql
ALTER ROLE app_reports IN DATABASE app SET work_mem = '256MB';
```

Why not the server: the limit applies to each sort or hash node, not each query. [The docs](https://www.postgresql.org/docs/current/runtime-config-resource.html) say the total can be many times `work_mem`. A complex query runs several sorts and hashes at the same time, and many sessions run at once.

Parallel workers each get their own limit too. And hash tables get `work_mem` times `hash_mem_multiplier`, which is 2.0 by default. A server-wide 256 MB with a few hundred connections is a memory bill nobody added up. One reporting role with a handful of connections is a bill you can add up.

Find out what spills before you raise anything. Set `log_temp_files = 0` for the role, which logs one line for every temporary file, with its size, when it is deleted. A positive value logs only files of at least that many kilobytes. Only a superuser, or a role granted `SET` on that parameter, can change it. A role setting made by a superuser still applies to that role's sessions at login.

```sql
ALTER ROLE app_reports IN DATABASE app SET log_temp_files = 0;
```

## What it costs

Memory, per node and per worker, for every query that role runs. In a test, two sorts in one query used 127,278 kB and 111,653 kB of memory side by side. That is 238,931 kB under a `work_mem` of 150 MB. In a parallel sort at 64 MB, the leader and both workers each sorted their own share. The leader spilled 29,304 kB past its limit, and the workers held 24,806 and 24,816 kB in memory. Size the number from the biggest spill in the log and the number of queries that role runs at once, not from the biggest table.

## What it risks

Thinking it applies when it does not. A role-in-database setting takes effect when a session starts, and nowhere else. A session that was already open when the setting changed kept 4 MB. So did another role in the same database, and the same role in another database.

A pool that holds its connections open keeps the old value until it reconnects. `SET ROLE` does not pick up the new role's settings either, [the docs say](https://www.postgresql.org/docs/current/sql-alterrole.html). When settings conflict, the role-in-database one wins over the role's own and the database's.

## How fast it works

For the next session, and only if the spill was the problem. With `log_temp_files = 0`, three runs of a two-million-row sort at 4 MB wrote three temporary files of 50,143,232 bytes each. That made three log lines, and `pg_stat_database.temp_bytes` grew by 150,429,696. After the setting went to 256 MB, the same sort ran in memory (`Sort Method: quicksort  Memory: 111653kB`), and no file or log line appeared.

It did not run faster. At 4 MB the sort took 1.03 to 1.05 seconds, and in memory it took 1.21. On a second pass of the same test the times were 1.41 to 1.48 and 1.52 to 1.54 seconds. The spill wrote 48,968 kB to a fast disk that the operating system cached, and the in-memory sort was no quicker than that.

Wider rows showed a small gain. `SELECT *` sorted at 4 MB took 1.35 to 1.38 seconds and wrote 246,640 kB. At 256 MB it still spilled (246,544 kB, same time), and at 1 GB it sorted in memory in 1.20 seconds. Two passes of the same test differed by up to 40%, so compare settings inside one run, and treat a gain this small as noise until it repeats. Raise it where the log shows files and the timing shows a gain, and measure the gain.

Hash joins move the same way, in steps. A hash join at 4 MB split into 32 batches at `hash_mem_multiplier = 1.0`. It used 16 at the default 2.0 and 8 at 4.0, with the hash table at 3,232, 6,449 and 12,897 kB. A `work_mem` of 8 MB with a multiplier of 1.0 gave the same 16 batches as the default. The join's time barely moved (798 to 837 ms in all four runs). One hash join at the defaults left 30 temporary files, 30 log lines at `log_temp_files = 0`.

## When it backfires

A number that is too small for the rows. The `SELECT *` sort needed 314,777 kB in memory. At 256 MB it still wrote a 246,544 kB temporary file, in the same time as at 4 MB. Ask for fewer rows or columns first ([Ask for less](ask-for-less.md)).

## Evidence

Demo code and measurements: [evidence/raise-work-mem-for-one-role.md](../evidence/raise-work-mem-for-one-role.md). Open it to quote a number or run the demo.

## Reading

- [PostgreSQL documentation: Resource Consumption (work_mem, hash_mem_multiplier)](https://www.postgresql.org/docs/current/runtime-config-resource.html)
- [PostgreSQL documentation: Error Reporting and Logging (log_temp_files)](https://www.postgresql.org/docs/current/runtime-config-logging.html)
- [PostgreSQL documentation: ALTER ROLE](https://www.postgresql.org/docs/current/sql-alterrole.html)
