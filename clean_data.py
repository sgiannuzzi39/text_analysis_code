import pandas as pd

# File paths
input_path = "/Users/sofiagiannuzzi/Desktop/text_analysis_code/output/articles_index.csv"
output_path = "/Users/sofiagiannuzzi/Desktop/text_analysis_code/output/articles_index_cleaned.csv"

# Read the CSV
df = pd.read_csv(input_path)

# Function to infer publication name from URL
def infer_publication(url):
    url = url.lower()
    if "usatoday.com" in url:
        return "USA Today"
    elif "patriotledger.com" in url:
        return "The Patriot Ledger"
    elif "capecodtimes.com" in url:
        return "Cape Cod Times"
    elif "metrowestdailynews.com" in url:
        return "MetroWest Daily News"
    elif "telegram.com" in url:
        return "Worcester Telegram & Gazette"
    elif "southcoasttoday.com" in url:
        return "SouthCoast Today"
    elif "wickedlocal.com" in url:
        return "Wicked Local"
    elif "enterprisenews.com" in url:
        return "The Enterprise"
    elif "fayobserver.com" in url:
        return "The Fayetteville Observer"
    elif "providencejournal.com" in url:
        return "The Providence Journal"
    elif "milforddailynews.com" in url:
        return "Milford Daily News"
    elif "heraldnews.com" in url:
        return "The Herald News"
    elif "tauntongazette.com" in url:
        return "Taunton Daily Gazette"
    else:
        return "Local Paper"  # fallback for unknown URLs

# Update publication names
df["publication"] = df["url"].apply(infer_publication)

# Drop byline column if it exists
if "byline" in df.columns:
    df = df.drop(columns=["byline"])

# Convert iso_date to datetime and sort
df["iso_date"] = pd.to_datetime(df["iso_date"], errors="coerce")
df = df.sort_values(by="iso_date")

# Save cleaned CSV
df.to_csv(output_path, index=False)

print(f"✅ Cleaned and sorted CSV saved to: {output_path}")
