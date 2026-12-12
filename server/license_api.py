"""License endpoints used by the activation screen (always reachable, even while the tool is locked)."""
import license_client


def mount(app, Body):
    @app.get("/api/license/status")
    def lic_status():
        return license_client.status()

    @app.post("/api/license/activate")
    def lic_activate(body: dict = Body(...)):
        return license_client.activate(body.get("code") or "")

    @app.post("/api/license/recheck")
    def lic_recheck():
        return license_client.status(force=True)

    @app.post("/api/license/logout")
    def lic_logout():
        license_client.logout()
        return {"ok": True}
