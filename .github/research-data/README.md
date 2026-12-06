# Turbo164 research 8.0

The production research workflow keeps the V6.5 schedule, lead history and catalog publication checks. It uses retained V7 evidence for source discovery, exact variant rechecks, classification of sets and accessories, and vehicle-make corroboration tied to the same product. Archived observations feed a bounded rotating recheck queue. Only a current exact match enters publication review. The catalog is checked again at publication, and verified writeback is still required.

The pinned archive preserves the V7.1 checkpoint, report and 24 paired comparisons, including 342 source observations, the 81-candidate final queue, and the 6,989 V6.5 leads V7 had already migrated. The production state branch continues to track its existing lead history. The workflow reads artifact 15966476420 from the [final V7 run](https://github.com/Turbo164/turbo164.github.io/actions/runs/47599995901) and validates its exact bytes before using it. If GitHub no longer has the artifact, current-source research continues and reports that the archive queue is unavailable.

To rehearse the 81 retained candidates against a clean checkout of the catalog, download the original archive as `v7-final.zip` outside the repository and pass that path below. Omit `--live` to test the archive and catalog screens without making source requests.

```sh
python -m unittest discover -s tests -p 'test_research_*.py'
python -m research_engine.replay --catalog catalog.json --archive /path/to/v7-final.zip --output rehearsal --live
python -m research_engine.publish --dry-run --research-dir rehearsal
```

`rehearsal/v7-research-replay.json` records source checks and held candidates. `rehearsal/publication-result.json` records catalog checks and eligible entries. Both commands leave the catalog and the production checkpoint untouched.
