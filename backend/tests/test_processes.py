def test_process_and_machine_crud(client):
    # 1. Create Process
    payload = {
        "code": "WASH-BIO-STONE",
        "name": "Bio-Stone Enzyme Abrasion",
        "category": "WASHING",
        "standard_duration_minutes": 45,
        "standard_liquor_ratio": "1:6",
        "standard_temp_celsius": "55.00"
    }
    res = client.post("/api/v1/processes", json=payload)
    assert res.status_code == 201
    body = res.get_json()
    assert body["success"] is True
    assert body["data"]["code"] == "WASH-BIO-STONE"
    # String decimal (Requirement 5)
    assert body["data"]["standard_temp_celsius"] == "55.00"
    proc_id = body["data"]["id"]

    # 2. Get Process
    res = client.get(f"/api/v1/processes/{proc_id}")
    assert res.status_code == 200
    assert res.get_json()["data"]["name"] == "Bio-Stone Enzyme Abrasion"

    # 3. Create Machine
    machine_payload = {
        "code": "MC-WASH-01",
        "name": "Tonello Front-Loader 250kg",
        "machine_type": "FRONT_LOADER_WASHER",
        "max_capacity_kg": "250.00",
        "water_flow_rate_lpm": "80.00"
    }
    res = client.post("/api/v1/processes/machines", json=machine_payload)
    assert res.status_code == 201
    body = res.get_json()
    assert body["data"]["code"] == "MC-WASH-01"
    # String decimal (Requirement 5)
    assert body["data"]["max_capacity_kg"] == "250.00"
    assert body["data"]["water_flow_rate_lpm"] == "80.00"

    # 4. List Machines
    res = client.get("/api/v1/processes/machines")
    assert res.status_code == 200
    assert len(res.get_json()["data"]) >= 1

    # 5. Invalid decimal/integer validation (Requirement 4)
    res_bad_min = client.post("/api/v1/processes", json={
        "code": "WASH-BAD-MIN",
        "name": "Bad Min",
        "category": "WASHING",
        "standard_duration_minutes": "not-an-int"
    })
    assert res_bad_min.status_code == 400
    assert "integer" in res_bad_min.get_json()["message"]

    res_bad_cap = client.post("/api/v1/processes/machines", json={
        "code": "MC-BAD-CAP",
        "name": "Bad Machine",
        "machine_type": "WASHER",
        "max_capacity_kg": "invalid-capacity"
    })
    assert res_bad_cap.status_code == 400
    assert "Invalid decimal" in res_bad_cap.get_json()["message"]
