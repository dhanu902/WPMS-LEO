def test_vendor_crud(client):
    payload = {
        "code": "VEND-001",
        "company_name": "Archroma Chemicals Corp",
        "contact_person": "Elena Rostova",
        "email": "elena@archroma.example.com",
        "phone": "+4122119988",
        "address": "Industrial Park 7, Reinach, Switzerland",
        "tax_number": "CHE-11223344",
        "payment_terms_days": 30
    }
    # 1. Create
    res = client.post("/api/v1/vendors", json=payload)
    assert res.status_code == 201
    body = res.get_json()
    assert body["success"] is True
    assert body["data"]["code"] == "VEND-001"
    vendor_id = body["data"]["id"]

    # 2. Get
    res = client.get(f"/api/v1/vendors/{vendor_id}")
    assert res.status_code == 200
    assert res.get_json()["data"]["company_name"] == "Archroma Chemicals Corp"

    # 3. List
    res = client.get("/api/v1/vendors")
    assert res.status_code == 200
    assert len(res.get_json()["data"]) >= 1

    # 4. Update
    res = client.put(f"/api/v1/vendors/{vendor_id}", json={"phone": "+4122000000"})
    assert res.status_code == 200
    assert res.get_json()["data"]["phone"] == "+4122000000"

    # 5. Delete
    res = client.delete(f"/api/v1/vendors/{vendor_id}")
    assert res.status_code == 200
