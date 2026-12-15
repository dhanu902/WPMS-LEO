def test_customer_crud(client):
    # 1. Create Customer
    payload = {
        "code": "CUST-001",
        "company_name": "Apex Garments Ltd",
        "contact_person": "Rahim Khan",
        "email": "rahim@apexgarments.example.com",
        "phone": "+8801711223344",
        "billing_address": "Plot 42, Export Processing Zone, Dhaka",
        "tax_number": "TAX-889921",
        "payment_terms_days": 45,
        "credit_limit": 50000.00
    }
    res = client.post("/api/v1/customers", json=payload)
    assert res.status_code == 201
    body = res.get_json()
    assert body["success"] is True
    assert body["data"]["code"] == "CUST-001"
    # Verify DECIMAL returned as string (Requirement 5)
    assert isinstance(body["data"]["credit_limit"], str)
    assert body["data"]["credit_limit"] == "50000.00"
    customer_id = body["data"]["id"]

    # 2. Get Customer by ID
    res = client.get(f"/api/v1/customers/{customer_id}")
    assert res.status_code == 200
    body = res.get_json()
    assert body["data"]["company_name"] == "Apex Garments Ltd"

    # 3. List Customers
    res = client.get("/api/v1/customers")
    assert res.status_code == 200
    body = res.get_json()
    assert len(body["data"]) >= 1

    # 4. Update Customer
    update_payload = {"company_name": "Apex Garments Global Ltd", "credit_limit": "75000.00"}
    res = client.put(f"/api/v1/customers/{customer_id}", json=update_payload)
    assert res.status_code == 200
    body = res.get_json()
    assert body["data"]["company_name"] == "Apex Garments Global Ltd"
    assert body["data"]["credit_limit"] == "75000.00"

    # 5. Add Garment Style
    style_payload = {
        "style_code": "DNM-SLIM-501",
        "style_description": "Mens 5-Pocket Slim Denim",
        "garment_type": "Denim Jeans",
        "fabric_spec": "12.5oz Cotton-Spandex",
        "standard_unit_weight_kg": 0.680
    }
    res = client.post(f"/api/v1/customers/{customer_id}/styles", json=style_payload)
    assert res.status_code == 201
    body = res.get_json()
    assert body["data"]["style_code"] == "DNM-SLIM-501"
    assert isinstance(body["data"]["standard_unit_weight_kg"], str)

    # 6. Deactivate Customer
    res = client.delete(f"/api/v1/customers/{customer_id}")
    assert res.status_code == 200


def test_customer_validation(client):
    # Missing required code
    res = client.post("/api/v1/customers", json={"company_name": "Test Co"})
    assert res.status_code == 400
    body = res.get_json()
    assert body["success"] is False

    # Invalid email
    res = client.post("/api/v1/customers", json={
        "code": "CUST-INV",
        "company_name": "Test Co",
        "billing_address": "123 Street",
        "email": "not-an-email"
    })
    assert res.status_code == 400
    assert "Invalid email" in res.get_json()["message"]

    # Invalid decimal credit limit (Requirement 4: 400 not 500)
    res = client.post("/api/v1/customers", json={
        "code": "CUST-BAD-DEC",
        "company_name": "Bad Decimal Co",
        "billing_address": "123 Street",
        "credit_limit": "not-a-number"
    })
    assert res.status_code == 400
    assert "Invalid decimal" in res.get_json()["message"]


def test_rate_card_overlapping_rejection(client):
    """Requirement 1: Reject new rate if active rate exists with overlapping date window (400)."""
    # Create customer
    cust_res = client.post("/api/v1/customers", json={
        "code": "CUST-RATE-TEST",
        "company_name": "Rate Test Co",
        "billing_address": "Dhaka EPZ"
    })
    customer_id = cust_res.get_json()["data"]["id"]

    # Create process
    proc_res = client.post("/api/v1/processes", json={
        "code": "WASH-TEST-RATE",
        "name": "Test Enzyme Wash",
        "category": "WASHING"
    })
    process_id = proc_res.get_json()["data"]["id"]

    # 1. Establish an open-ended rate starting 2026-01-01 (effective_to is None)
    initial_rate_payload = {
        "process_definition_id": process_id,
        "unit_rate_per_piece": "0.4500",
        "effective_from": "2026-01-01"
    }
    res1 = client.post(f"/api/v1/customers/{customer_id}/rates", json=initial_rate_payload)
    assert res1.status_code == 201
    assert res1.get_json()["data"]["unit_rate_per_piece"] == "0.4500"

    # 2. Attempt to add a new rate starting 2026-06-01 (overlaps with open-ended existing rate)
    overlap_payload_1 = {
        "process_definition_id": process_id,
        "unit_rate_per_piece": "0.5500",
        "effective_from": "2026-06-01"
    }
    res2 = client.post(f"/api/v1/customers/{customer_id}/rates", json=overlap_payload_1)
    assert res2.status_code == 400
    assert "overlapping" in res2.get_json()["message"].lower()

    # 3. Attempt to add a new rate from 2025-11-01 to 2026-03-01 (overlaps 2026-01-01)
    overlap_payload_2 = {
        "process_definition_id": process_id,
        "unit_rate_per_piece": "0.5000",
        "effective_from": "2025-11-01",
        "effective_to": "2026-03-01"
    }
    res3 = client.post(f"/api/v1/customers/{customer_id}/rates", json=overlap_payload_2)
    assert res3.status_code == 400
    assert "overlapping" in res3.get_json()["message"].lower()

    # 4. Attempt invalid date format (Requirement 4)
    bad_date_payload = {
        "process_definition_id": process_id,
        "unit_rate_per_piece": "0.5000",
        "effective_from": "not-a-valid-date"
    }
    res4 = client.post(f"/api/v1/customers/{customer_id}/rates", json=bad_date_payload)
    assert res4.status_code == 400
    assert "Invalid date format" in res4.get_json()["message"]
