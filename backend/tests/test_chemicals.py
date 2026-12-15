def test_chemical_crud(client):
    payload = {
        "code": "CHEM-ENZ-01",
        "name": "Biolase Alpha Acid Cellulase",
        "category": "ENZYME",
        "uom": "KG",
        "hazard_class": "Class 8 - Corrosive",
        "reorder_level": 50.0,
        # Attempt to inject stock and valuation in create payload
        "current_stock_total": 500.0,
        "moving_avg_unit_cost": 25.00
    }
    # 1. Create - current_stock_total and moving_avg_unit_cost must be forced to 0.0000 (Requirement 3)
    res = client.post("/api/v1/chemicals", json=payload)
    assert res.status_code == 201
    body = res.get_json()
    assert body["success"] is True
    assert body["data"]["code"] == "CHEM-ENZ-01"
    # Verification of Requirement 3: always 0 on creation, returned as string (Requirement 5)
    assert body["data"]["current_stock_total"] == "0.0000"
    assert body["data"]["moving_avg_unit_cost"] == "0.0000"
    chem_id = body["data"]["id"]

    # 2. List
    res = client.get("/api/v1/chemicals")
    assert res.status_code == 200
    assert len(res.get_json()["data"]) >= 1

    # 3. Filter by category
    res = client.get("/api/v1/chemicals?category=ENZYME")
    assert res.status_code == 200
    assert any(c["code"] == "CHEM-ENZ-01" for c in res.get_json()["data"])

    # 4. Attempt to update stock and cost directly - must be ignored (Requirement 3)
    update_payload = {
        "reorder_level": "75.0000",
        "current_stock_total": "999.0000",
        "moving_avg_unit_cost": "99.0000"
    }
    res = client.put(f"/api/v1/chemicals/{chem_id}", json=update_payload)
    assert res.status_code == 200
    updated_data = res.get_json()["data"]
    assert updated_data["reorder_level"] == "75.0000"
    assert updated_data["current_stock_total"] == "0.0000"  # Must remain untouched
    assert updated_data["moving_avg_unit_cost"] == "0.0000" # Must remain untouched

    # 5. Delete
    res = client.delete(f"/api/v1/chemicals/{chem_id}")
    assert res.status_code == 200


def test_chemical_invalid_inputs(client):
    # Invalid category (Requirement 4)
    res = client.post("/api/v1/chemicals", json={
        "code": "CHEM-BAD-CAT",
        "name": "Invalid Chem",
        "category": "RADIOACTIVE_URANIUM",
        "uom": "KG"
    })
    assert res.status_code == 400
    assert "Invalid category" in res.get_json()["message"]

    # Invalid reorder decimal (Requirement 4: 400 not 500)
    res = client.post("/api/v1/chemicals", json={
        "code": "CHEM-BAD-DEC",
        "name": "Bad Decimal Chem",
        "category": "BLEACH",
        "uom": "LITER",
        "reorder_level": "not-a-decimal"
    })
    assert res.status_code == 400
    assert "Invalid decimal" in res.get_json()["message"]
