import requests
from bs4 import BeautifulSoup

def get_imdb_type(imdb_id):
    url = f"https://www.imdb.com/title/{imdb_id}/"
    r = requests.get(url, headers={"Accept-Language": "en-US"})
    soup = BeautifulSoup(r.text, "html.parser")
    og_type = soup.find("meta", property="og:type")
    if og_type:
        if "movie" in og_type['content']:
            return "movie"
        elif "tv" in og_type['content']:
            return "series"
    return "unknown"

print(get_imdb_type("tt1375666"))  # movie
print(get_imdb_type("tt0944947"))  # series