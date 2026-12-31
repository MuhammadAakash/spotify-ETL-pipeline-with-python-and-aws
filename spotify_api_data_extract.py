import json
import os

import spotipy
from spotipy.cache_handler import MemoryCacheHandler
from spotipy.oauth2 import SpotifyOAuth
import boto3
from datetime import datetime

PLAYLIST_LINK = "https://open.spotify.com/playlist/50VrY3DgKz0BhxvoloXfe0"

def get_spotify_client():
    auth = SpotifyOAuth(
        client_id=os.environ["client_id"],
        client_secret=os.environ["client_secret"],
        redirect_uri="http://127.0.0.1:8080/callback",
        scope="playlist-read-private",
        cache_handler=MemoryCacheHandler(),  # Lambda can't write a .cache file
        open_browser=False,
    )
    # Swap the saved refresh token for a new access token. No browser needed.
    token = auth.refresh_access_token(os.environ["refresh_token"])
    return spotipy.Spotify(auth=token["access_token"], requests_timeout=10, retries=2)


def lambda_handler(event, context):
    sp = get_spotify_client()

    playlist_id = PLAYLIST_LINK.split("/")[-1].split("?")[0]

    spotify_data = sp._get(f"playlists/{playlist_id}/items", limit=50, offset=0, additional_types="track")
    
    filename = "spotify_raw_" + str(datetime.now()) + ".json"
    client = boto3.client('s3')

    client.put_object(
        Bucket="spotify-etl-pipeline-aakash",
        Key="raw_data/to_processed/" + filename,
        Body=json.dumps(spotify_data)
    )

    