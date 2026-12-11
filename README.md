## Not That Movie

[![Deploy](https://github.com/lajanki/not_that_movie/actions/workflows/deploy.yml/badge.svg)](https://github.com/lajanki/not_that_movie/actions/workflows/deploy.yml)

A Python Flask webapp for poorly translated movie plots. Deployed to Google App Engine.

> In Port Royal, Jack will be hanged for Piraci. Elizabeth redirects Norruring's attention as he tries to save,
> but Jack and Will is surrounded by Lizabeth.
> Governor Svann Padar comes and gives his blessing and gives his blessing and gives his blessing and gives his
> blessing to bless his blessings to bless her blessing.
>
> _Pirates: The Caribbean_

The project is managed with [uv](https://docs.astral.sh/uv/).


### Data flow
Movie plots are pregenerated at regular intervals by translating existing plots from Wikipedia back to English
via a chain of intermediary languages using Google Translate. To keep the results genuinely broken
(modern neural translation is otherwise good enough to survive round trips nearly verbatim), the chain
is stacked against the translator:
 * intermediary languages are drawn from a curated pool of low-resource and typologically distant languages
 * each section gets its own randomized language chain
 * each line is translated separately and its sentences are isolated from each other,
   denying the translator surrounding context
 * text is lightly degraded (casing, diacritics) before every hop

Generated plots are stored to a public Cloud Storage bucket to be read by the frontend.

Additionally, a poster image is generated via OpenAI image model.

![User flow](./docs/user_flow.png)


### Running locally
The project can be run over localhost with Flask development server.

With `uv` installed, first start the server with
```shell
uv run flask --app webserver.views:app run --debug
```

Background tasks for generating new content can be run with something like

To generate a set of _2_ movie translations, run:
 ```shell
uv run -m jobs.main --type movie --batch_size 2
``` 
Resulting plots are stored to the _dev_ bucket `dev_not_that_movie`.

For development purposes a preview mode exists which stores the generated content, along with
additional statistics, locally:
```shell
uv run -m jobs.main --type movie --batch_size 2 --preview
```
The output is written to `temp/`.

`preview.txt` contains the original and translated content, language chains used as well as 
a numeric similarity scores for movie plots.

Optionally, movie image generation moderation results can be stored separately
with `--moderate`. Moderation results can be used to inspect why an image request
was rejected, but does require OpenAI credentials through `OPENAI_API_KEY`.

To run with actual image generation instead, enable the staging runtime:
```shell
export OPENAI_API_KEY=$(gcloud secrets versions access latest --secret not-that-movie-open-ai-api-key)
ENV=stg uv run -m jobs.main --type movie --batch_size 2
```

> [!NOTE]  
> The Google Translate API is rate limited. Each generation request translates every line of every section
> individually through the language chain, resulting in many API calls per movie. Therefore, it is better to make
> several generation calls with moderate `batch_size` over a timeframe than to use a large batch size.


### Unit tests
Unit tests for the Python backend can be run with
```bash
uv run pytest
```

### Caveats
The project uses a third party Google Translate library: [googletrans](https://github.com/ssut/py-googletrans). It is not an official Google product and is not guaranteed to be stable. Translations calls may fail with indirect error messages, this is likely related to API rate limits.

Similarly, Wikipedia movie plot content is web scraped using the page content endpoint of the API [https://en.wikipedia.org/api/rest_v1/](https://en.wikipedia.org/api/rest_v1/).
This relies on certain html elements like `section > h2#Plot` being available on the page and as such may break on major changes on Wikipedia's underlying page template. 

### Adding new source movies
The base set of movies to choose for the translations is definied as text files in `data/`. These include:
 * recent popular movies
 * best selling movies in the USA
 * IMDB top 250 movies

On each translation request, a random subset of movies is selected using the configured source-list weights.
Selection avoids duplicate article titles within a batch. Movies present in multiple lists
can still be more likely to be selected, and may be generated again in later batches.

New source lists can be added here, but a weight needs to be defined in [jobs/data/weight_config.json](jobs/data/weight_config.json) in order for it to be considered for
the rotation.

Movie names need to be in the format they are in the url of the corresponding Wikipedia article, ie. for the 1991 Disney _Beauty and the Beast_ use `Beauty_and_the_Beast_(1991_film)` as in https://en.wikipedia.org/wiki/Beauty_and_the_Beast_(1991_film).

### Deploy to production
The webserver is deployed to App Engine. The background content generation tasks are deployed as Cloud Run jobs.
The deployments are managed through GitHub Actions workflow.
