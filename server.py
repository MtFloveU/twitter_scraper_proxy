import json
import base64
import argparse
import asyncio
from fastapi import FastAPI, Depends, HTTPException, Query, Security
from fastapi.security.api_key import APIKeyQuery
from fastapi.responses import JSONResponse
from curl_cffi.requests import AsyncSession
import uvicorn

# ==========================================
# Global configuration (initialized from command line arguments)
# ==========================================
parser = argparse.ArgumentParser(
    description="Twitter Scraper Proxy - High Availability Proxy Server",
    formatter_class=argparse.ArgumentDefaultsHelpFormatter
)
parser.add_argument("-H", "--host", default="0.0.0.0", help="Server listen address")
parser.add_argument("-p", "--port", type=int, default=8000, help="Server listen port")
parser.add_argument("-k", "--apikey", default="super_secret_key_999", help="API Key for access validation")
parser.add_argument("-x", "--proxy", default=None, help="Upstream SOCKS5 proxy (e.g.: socks5://127.0.0.1:1080)")
parser.add_argument("-r", "--retries", type=int, default=10, help="Maximum network error retry attempts (-1 for infinite retries until success)")
parser.add_argument("-P", "--path", default="/fetch", help="Custom API endpoint path")

# Parse known args so it doesn't crash if run with uvicorn's CLI args
args, _ = parser.parse_known_args()

SERVER_CONFIG = {
    "api_key": args.apikey,
    "proxy": args.proxy,
    "max_retries": args.retries,
    "path": args.path,
    "host": args.host,
    "port": args.port
}

app = FastAPI(title="Twitter Scraper Proxy")
api_key_query = APIKeyQuery(name="apikey", auto_error=False)

def verify_api_key(apikey: str = Security(api_key_query)):
    if apikey != SERVER_CONFIG["api_key"]:
        raise HTTPException(status_code=403, detail="Invalid API Key!")
    return apikey

@app.get(SERVER_CONFIG["path"])
async def proxy_request(
    target_url: str = Query(..., description="Target URL to request"),
    req_headers: str = Query(..., description="URL-encoded Headers JSON string"),
    apikey: str = Depends(verify_api_key)
):
    # 1. Parse Headers
    try:
        parsed_headers = json.loads(req_headers)
    except Exception as e:
        raise HTTPException(status_code=400, detail=f"Failed to parse Headers: {e}")

    print(f"🚀 Received request, preparing to fetch: {target_url[:70]}...")

    # 2. Construct proxy configuration
    proxies = None
    if SERVER_CONFIG["proxy"]:
        proxies = {
            "http": SERVER_CONFIG["proxy"],
            "https": SERVER_CONFIG["proxy"],
        }

    attempt = 0
    max_retries = SERVER_CONFIG["max_retries"]

    # 3. Robust exception retry loop
    while True:
        attempt += 1
        try:
            # Use AsyncSession to prevent long requests and sleep from blocking FastAPI's event loop
            async with AsyncSession(impersonate="chrome110", proxies=proxies) as session:
                res = await session.get(
                    url=target_url, 
                    headers=parsed_headers, 
                    timeout=30
                )
            
            # Treat the response as text regardless of whether it's plain JSON or an HTML error page
            raw_text = res.text
            
            # Core modification: Base64 encode the raw response text
            encoded_bytes = base64.b64encode(raw_text.encode('utf-8'))
            encoded_str = encoded_bytes.decode('utf-8')

            print(f"✅ Fetch successful (Attempt: {attempt}): {target_url[:50]}...")
            return JSONResponse(content={
                "proxy_status": "success",
                "target_status_code": res.status_code,
                "raw_response_base64": encoded_str
            })

        except Exception as e:
            print(f"❌ Network request exception (Attempt {attempt}): {e}")
            
            # If a maximum number of retries is configured and reached, throw an exception
            if max_retries != -1 and attempt >= max_retries:
                print(f"🛑 Maximum retry limit reached ({max_retries}), returning error to frontend.")
                raise HTTPException(
                    status_code=502, 
                    detail=f"Failed to request target URL after {attempt} retries. Last error: {str(e)}"
                )
            
            # Exponential backoff algorithm: wait time increases by 2, 4, 8, 16, up to a maximum of 30 seconds
            wait_time = min(2 ** attempt, 30)
            print(f"⏳ Connection failed, retrying in {wait_time} seconds...")
            await asyncio.sleep(wait_time)

if __name__ == "__main__":
    print("="*50)
    print("🚀 Starting Twitter Scraper Proxy service")
    print(f"📍 Listen address: {SERVER_CONFIG['host']}:{SERVER_CONFIG['port']}")
    print(f"🔗 API Path: {SERVER_CONFIG['path']}")
    print(f"🔑 API Key: {SERVER_CONFIG['api_key']}")
    print(f"🌐 Upstream proxy: {SERVER_CONFIG['proxy'] if SERVER_CONFIG['proxy'] else 'Not used (Direct connection)'}")
    print(f"🔄 Retry mechanism: {'Infinite retries until success' if SERVER_CONFIG['max_retries'] == -1 else f'Max {SERVER_CONFIG['max_retries']} retries'}")
    print("="*50)
    
    # Start Uvicorn service
    uvicorn.run(app, host=SERVER_CONFIG["host"], port=SERVER_CONFIG["port"])
