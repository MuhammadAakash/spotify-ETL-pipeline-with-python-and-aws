# Spotify ETL Pipeline with Python and AWS

A serverless data pipeline that pulls songs from a Spotify playlist on a schedule, cleans them into three tables, and makes them ready to query with SQL.

Once deployed, it runs by itself. A timer starts the extraction, and each new raw file starts the transformation.

**Tech stack:** Python, pandas, Spotipy, AWS Lambda, Amazon S3, Amazon EventBridge, AWS Glue, Amazon Athena

## Architecture

![Animated diagram of the pipeline in nine steps. EventBridge starts the extract Lambda function, which gets the playlist from Spotify and saves it to S3 as JSON. The new file triggers the transform Lambda function, which saves songs, albums and artists as CSV files in S3. A Glue crawler reads them and creates tables in the Glue Data Catalog, and Athena queries the tables with SQL.](assets/spotify-etl-pipeline.gif)

## How it works

| Stage | What happens |
|---|---|
| **1. Extract** | EventBridge runs the first Lambda function on a schedule. It gets a new Spotify access token, reads the playlist, and saves the response to S3 as JSON. |
| **2. Transform** | The new JSON file triggers the second Lambda function. It splits the data into songs, albums and artists, removes repeated albums and artists, converts the dates, and saves three CSV files. It then moves the raw file to `processed/`. |
| **3. Load** | A Glue crawler scans the CSV files, works out the columns, and creates the database tables in the Glue Data Catalog. |
| **4. Query** | Athena uses those tables to run SQL directly on the files in S3. There is no database server to manage. |

### S3 layout

```text
your-bucket/
├── raw_data/
│   ├── to_processed/     # new JSON files, waiting to be transformed
│   └── processed/        # JSON files that have been transformed
├── transformed_data/
│   ├── songs_data/
│   ├── album_data/
│   └── artist_data/
└── athena-results/       # Athena query output
```

## Data model

**`songs_data`**

| Column | Description |
|---|---|
| `song_id` | Spotify track ID |
| `song_name` | Track name |
| `duration_ms` | Length in milliseconds |
| `url` | Link to the track on Spotify |
| `song_added` | When the track was added to the playlist (UTC) |
| `album_id` | Links to `album_data` |
| `artist_id` | The album's main artist. Links to `artist_data` |

**`album_data`**

| Column | Description |
|---|---|
| `album_id` | Spotify album ID |
| `album_name` | Album name |
| `album_release_date` | Release date. If Spotify only gives a year or month, the first day is used |
| `album_total_tracks` | Number of tracks on the album |
| `album_url` | Link to the album on Spotify |

**`artist_data`**

| Column | Description |
|---|---|
| `artist_id` | Spotify artist ID |
| `artist_name` | Artist name |
| `external_url` | Spotify Web API address for the artist |

`artist_data` lists the artists credited on each track. If an album's main artist isn't credited on the track itself, that song has no match in `artist_data`.

## Project files

| File | Purpose |
|---|---|
| [`spotify_api_data_extract.py`](spotify_api_data_extract.py) | Extraction Lambda function |
| [`spotify_tranformation_load_function.py`](spotify_tranformation_load_function.py) | Transformation Lambda function |
| [`Spotify Pipeline with Python and AWS.ipynb`](Spotify%20Pipeline%20with%20Python%20and%20AWS.ipynb) | Notebook used to explore the API, build the transformations, and get the refresh token |

## Setup

You need an AWS account, a Spotify Premium account (required for the Web API), and Python 3 on your computer.

Keep the S3 bucket, both Lambda functions, Glue and Athena in the same AWS region.

### 1. Get your Spotify credentials

1. Create an app in the [Spotify Developer Dashboard](https://developer.spotify.com/dashboard) and add `http://127.0.0.1:8080/callback` as a redirect URI.
2. Open the notebook and replace `CLIENT_ID` and `CLIENT_SECRET` with your app's values.
3. Run the first cell to install Spotipy, then the cell near the end that prints `refresh_token`. Log in when the browser opens, then copy the token.

> **Keep these private.** Remove the credentials and clear the notebook's output before you commit it.

### 2. Create the S3 bucket

1. Create a bucket with the folders shown in [S3 layout](#s3-layout).
2. In both Python files, replace `spotify-etl-pipeline-aakash` with your bucket name.

### 3. Create the extraction function

1. Build a Lambda layer that contains Spotipy:

   ```bash
   pip install spotipy --target python \
     --platform manylinux2014_x86_64 --python-version 3.14 --only-binary=:all:
   zip -r spotipy-layer.zip python
   ```

2. Create a Lambda function with the Python 3.14 runtime and `x86_64` architecture, and attach the layer.
3. Paste in the code from `spotify_api_data_extract.py`. To use a different playlist, change `PLAYLIST_LINK`.
4. Add three environment variables: `client_id`, `client_secret` and `refresh_token`.
5. Set the timeout to 1 minute.
6. Allow the function's role to use `s3:PutObject` on the bucket.
7. Add an EventBridge trigger with a schedule such as `rate(1 day)`. For testing, `rate(1 minute)` gives quick results, but turn it off afterwards.

### 4. Create the transformation function

1. Create a second Lambda function with the same runtime and architecture.
2. Attach the AWS-managed layer `AWSSDKPandas-Python314`, which includes pandas and NumPy. The version in the layer's name must match the runtime.
3. Paste in the code from `spotify_tranformation_load_function.py`.
4. Set the memory to 512 MB and the timeout to 1 minute.
5. Allow the function's role to use `s3:ListBucket`, `s3:GetObject`, `s3:PutObject` and `s3:DeleteObject` on the bucket.
6. Add an S3 trigger:

   | Setting | Value |
   |---|---|
   | Event type | All object create events |
   | Prefix | `raw_data/to_processed/` |
   | Suffix | `.json` |

### 5. Create the tables with AWS Glue

1. Create a CSV classifier with these settings:

   | Setting | Value | Why |
   |---|---|---|
   | Delimiter | Comma | |
   | Quote symbol | `"` | |
   | Column headings | Has headings | Stops the header appearing as a row of data |
   | CSV SerDe | Open CSV SerDe | Keeps names that contain commas in one column |

2. Create a Glue database.
3. Create a crawler that uses the classifier, reads `s3://your-bucket/transformed_data/`, and writes to that database.
4. Run the crawler. It creates `songs_data`, `album_data` and `artist_data`.

### 6. Query with Athena

1. In the Athena settings, set the query result location to `s3://your-bucket/athena-results/`.
2. Select your database and run a query.

## Example queries

Every run saves the full playlist again, so the tables contain repeated rows. These queries use `DISTINCT` to count each song once. The results come from 50 songs copied from Spotify's Top Songs Global playlist into my own playlist in December 2026. Spotify's API only returns songs from playlists you own or collaborate on.

**Which artists appear most?**

```sql
SELECT ar.artist_name, COUNT(DISTINCT s.song_id) AS songs
FROM songs_data s
JOIN artist_data ar ON s.artist_id = ar.artist_id
GROUP BY ar.artist_name
ORDER BY songs DESC, ar.artist_name
LIMIT 5;
```

| artist_name | songs |
|---|---|
| Frank Sinatra | 3 |
| Justin Bieber | 2 |
| Kelly Clarkson | 2 |
| Michael Bublé | 2 |
| Nat King Cole | 2 |

**Which decades are the albums from?**

```sql
WITH dated AS (
    SELECT s.song_id, year(CAST(al.album_release_date AS date)) AS release_year
    FROM songs_data s
    JOIN album_data al ON s.album_id = al.album_id
)
SELECT release_year - release_year % 10 AS decade, COUNT(DISTINCT song_id) AS songs
FROM dated
GROUP BY release_year - release_year % 10
ORDER BY decade;
```

| decade | songs |
|---|---|
| 1950 | 5 |
| 1960 | 3 |
| 1970 | 1 |
| 1980 | 5 |
| 1990 | 5 |
| 2000 | 2 |
| 2010 | 9 |
| 2020 | 20 |

## Troubleshooting

| Problem | Cause and fix |
|---|---|
| `Unable to import required dependency numpy` | The pandas layer doesn't match the Lambda runtime. Use the layer built for the same Python version and architecture. |
| The S3 trigger never runs | The prefix doesn't match the file path exactly. Check it for extra spaces. |
| Athena shows the column names as the first row | The crawler missed the header, which happens when every column is text. Use the classifier in step 5, or run `ALTER TABLE artist_data SET TBLPROPERTIES ('skip.header.line.count' = '1');` |
| Athena says `No output location provided` | Set a query result location (step 6). |
| `INVALID_CAST_ARGUMENT: Value cannot be cast to date` | A name contains a comma, so the row was split in the wrong place. Use the classifier in step 5, delete the tables, then run a new crawler. |

## Limitations and next steps

- **Read longer playlists.** The extraction function currently reads only the first 50 items.
- **Store each song once.** Each run adds a full copy of the playlist. Loading only new songs would remove the need for `DISTINCT`.
- **Switch from CSV to Parquet.** Athena would scan less data, which makes queries faster and cheaper.
- **Automate the setup.** Defining the AWS resources in Terraform or AWS SAM would replace the manual steps.
