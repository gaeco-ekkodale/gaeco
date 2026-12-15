# Models of the apps

One folder per app that runs with gaeco-ext, named by the app's `packageId`. Each holds the app's
ontologies (`*.ttl`) and guidelines (`*.guideline`), the files of `_docker/gaeco/` in the app's repository.

`seed.py` uploads them after the base models of `../models/`, with the app as owner, as installing the
app's package does (`PUT /api/apps/<packageId>/models`). Without them the event router refuses the app's
relations, and the rights of the showcase use cases leave out the app's classes.
