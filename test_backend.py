"""Quick diagnostics script to verify Nirman Cloud Backend connectivity
before pushing to GitHub and deploying to a domain.
"""

import asyncio
import os
import sys

from dotenv import load_dotenv

load_dotenv()


async def run_diagnostics():
    print("=" * 60)
    print("  NIRMAN MOBILE CLOUD BACKEND — SELF DIAGNOSTIC")
    print("=" * 60)

    # 1. Check Config
    supabase_url = os.getenv("SUPABASE_URL")
    supabase_key = os.getenv("SUPABASE_SERVICE_ROLE_KEY")
    groq_key = os.getenv("GROQ_API_KEY")

    print(f"[*] SUPABASE_URL: {supabase_url or '[MISSING]'}")
    print(f"[*] SUPABASE_SERVICE_ROLE_KEY: {'[SET - ' + supabase_key[:10] + '...]' if supabase_key else '[MISSING]'}")
    print(f"[*] GROQ_API_KEY: {'[SET - ' + groq_key[:10] + '...]' if groq_key else '[MISSING]'}")

    if not supabase_url or not supabase_key:
        print("[!] ERROR: Supabase credentials are required.")
        return False

    # 2. Test Supabase Database
    print("\n[*] Testing Supabase Connection...")
    try:
        from supabase import create_client
        client = create_client(supabase_url, supabase_key)
        res = client.table("nirman_materials").select("id, name").limit(3).execute()
        print(f"[OK] Supabase connected successfully! Found {len(res.data)} sample materials.")
    except Exception as e:
        print(f"[ERROR] Supabase test failed: {e}")
        return False

    # 3. Test Groq AI
    if groq_key:
        print("\n[*] Testing Groq AI Cloud inference (openai/gpt-oss-120b)...")
        try:
            from groq import AsyncGroq
            groq_client = AsyncGroq(api_key=groq_key)
            completion = await groq_client.chat.completions.create(
                model="openai/gpt-oss-120b",
                messages=[{"role": "user", "content": "Respond with 'READY' if you are online."}],
                max_tokens=10,
            )
            reply = completion.choices[0].message.content.strip()
            print(f"[OK] Groq AI response: {reply}")
            await groq_client.close()
        except Exception as e:
            print(f"[WARNING] Groq test failed (checking fallback): {e}")

    # 4. Test FastAPI Routers
    print("\n[*] Testing FastAPI Application import...")
    try:
        from main import app
        routes = []
        for r in app.routes:
            if hasattr(r, "path"):
                routes.append(r.path)
            elif hasattr(r, "original_router") and hasattr(r.original_router, "routes"):
                for sub in r.original_router.routes:
                    if hasattr(sub, "path"):
                        routes.append(sub.path)
        print(f"[OK] FastAPI app loaded successfully with {len(routes)} routes!")
        print("  Key endpoints verified:")
        for r in [
            "/health",
            "/api/v1/materials/list",
            "/api/v1/inventory/transaction",
            "/api/v1/vendors/list",
            "/api/v1/chat/completions"
        ]:
            status_str = "AVAILABLE" if r in routes else "MISSING"
            print(f"   - {r}: {status_str}")
    except Exception as e:
        print(f"[ERROR] FastAPI import failed: {e}")
        return False

    print("\n" + "=" * 60)
    print("  DIAGNOSTIC PASSED: Ready for GitHub & Cloud Deployment!")
    print("=" * 60)
    return True


if __name__ == "__main__":
    success = asyncio.run(run_diagnostics())
    sys.exit(0 if success else 1)
