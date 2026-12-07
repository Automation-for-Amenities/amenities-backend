import pytest


class TestAuth:
    """Test authentication endpoints: register and login."""

    @pytest.mark.asyncio
    async def test_register_user_success(self, client):
        """Test successful user registration."""
        r = await client.post(
            f"{client.base_url}/api/v1/public/auth/register",
            json={
                "customer_name": "John Doe",
                "phone_number": "+27123456789",
                "email": "john@example.com",
                "password": "password123"
            }
        )
        assert r.status_code == 201, r.text
        data = r.json()["data"]
        assert "access_token" in data
        assert data["token_type"] == "bearer"
        assert "expires_in" in data
        assert data["user"]["customer_name"] == "John Doe"
        assert data["user"]["phone_number"] == "+27123456789"
        assert data["user"]["email"] == "john@example.com"
        assert data["user"]["role"] == "account_holder"

    @pytest.mark.asyncio
    async def test_register_user_duplicate_phone(self, client):
        """Test registration fails with duplicate phone number."""
        # Register first user
        await client.post(
            f"{client.base_url}/api/v1/public/auth/register",
            json={
                "customer_name": "John Doe",
                "phone_number": "+27123456789",
                "email": "john@example.com",
                "password": "password123"
            }
        )
        # Try to register with same phone
        r = await client.post(
            f"{client.base_url}/api/v1/public/auth/register",
            json={
                "customer_name": "Jane Doe",
                "phone_number": "+27123456789",
                "email": "jane@example.com",
                "password": "password123"
            }
        )
        assert r.status_code == 409, r.text
        assert r.json()["error"]["code"] == "PHONE_EXISTS"

    @pytest.mark.asyncio
    async def test_register_user_duplicate_email(self, client):
        """Test registration fails with duplicate email."""
        # Register first user
        await client.post(
            f"{client.base_url}/api/v1/public/auth/register",
            json={
                "customer_name": "John Doe",
                "phone_number": "+27123456789",
                "email": "john@example.com",
                "password": "password123"
            }
        )
        # Try to register with same email
        r = await client.post(
            f"{client.base_url}/api/v1/public/auth/register",
            json={
                "customer_name": "Jane Doe",
                "phone_number": "+27123456788",
                "email": "john@example.com",
                "password": "password123"
            }
        )
        assert r.status_code == 409, r.text
        assert r.json()["error"]["code"] == "EMAIL_EXISTS"

    @pytest.mark.asyncio
    async def test_register_user_without_email(self, client):
        """Test registration works without email."""
        r = await client.post(
            f"{client.base_url}/api/v1/public/auth/register",
            json={
                "customer_name": "John Doe",
                "phone_number": "+27123456789",
                "password": "password123"
            }
        )
        assert r.status_code == 201, r.text
        data = r.json()["data"]
        assert data["user"]["email"] is None

    @pytest.mark.asyncio
    async def test_register_user_invalid_password(self, client):
        """Test registration fails with password too short."""
        r = await client.post(
            f"{client.base_url}/api/v1/public/auth/register",
            json={
                "customer_name": "John Doe",
                "phone_number": "+27123456789",
                "password": "short"
            }
        )
        assert r.status_code == 422, r.text  # Pydantic validation error

    @pytest.mark.asyncio
    async def test_login_success(self, client):
        """Test successful login."""
        # Register first
        await client.post(
            f"{client.base_url}/api/v1/public/auth/register",
            json={
                "customer_name": "John Doe",
                "phone_number": "+27123456789",
                "password": "password123"
            }
        )
        # Login
        r = await client.post(
            f"{client.base_url}/api/v1/public/auth/login",
            json={
                "phone_number": "+27123456789",
                "password": "password123"
            }
        )
        assert r.status_code == 200, r.text
        data = r.json()["data"]
        assert "access_token" in data
        assert data["token_type"] == "bearer"
        assert "expires_in" in data
        assert data["user"]["customer_name"] == "John Doe"
        assert data["user"]["phone_number"] == "+27123456789"

    @pytest.mark.asyncio
    async def test_login_invalid_password(self, client):
        """Test login fails with wrong password."""
        # Register first
        await client.post(
            f"{client.base_url}/api/v1/public/auth/register",
            json={
                "customer_name": "John Doe",
                "phone_number": "+27123456789",
                "password": "password123"
            }
        )
        # Login with wrong password
        r = await client.post(
            f"{client.base_url}/api/v1/public/auth/login",
            json={
                "phone_number": "+27123456789",
                "password": "wrongpassword"
            }
        )
        assert r.status_code == 401, r.text
        assert r.json()["error"]["code"] == "INVALID_CREDENTIALS"

    @pytest.mark.asyncio
    async def test_login_nonexistent_user(self, client):
        """Test login fails for non-existent user."""
        r = await client.post(
            f"{client.base_url}/api/v1/public/auth/login",
            json={
                "phone_number": "+27123456789",
                "password": "password123"
            }
        )
        assert r.status_code == 401, r.text
        assert r.json()["error"]["code"] == "INVALID_CREDENTIALS"

    @pytest.mark.asyncio
    async def test_get_users(self, client):
        """Test getting all users."""
        # Register a couple of users
        await client.post(
            f"{client.base_url}/api/v1/public/auth/register",
            json={
                "customer_name": "John Doe",
                "phone_number": "+27123456789",
                "password": "password123"
            }
        )
        await client.post(
            f"{client.base_url}/api/v1/public/auth/register",
            json={
                "customer_name": "Jane Smith",
                "phone_number": "+27123456788",
                "password": "password123"
            }
        )
        r = await client.get(f"{client.base_url}/api/v1/public/auth/users")
        assert r.status_code == 200, r.text
        data = r.json()["data"]
        assert len(data) == 2
        assert data[0]["customer_name"] == "Jane Smith"  # Most recent first

    @pytest.mark.asyncio
    async def test_get_user_by_id(self, client):
        """Test getting a specific user by ID."""
        # Register a user
        reg = await client.post(
            f"{client.base_url}/api/v1/public/auth/register",
            json={
                "customer_name": "John Doe",
                "phone_number": "+27123456789",
                "password": "password123"
            }
        )
        user_id = reg.json()["data"]["user"]["id"]
        # Get user by ID
        r = await client.get(f"{client.base_url}/api/v1/public/auth/users/{user_id}")
        assert r.status_code == 200, r.text
        data = r.json()["data"]
        assert data["customer_name"] == "John Doe"
        assert data["phone_number"] == "+27123456789"

    @pytest.mark.asyncio
    async def test_get_user_by_id_not_found(self, client):
        """Test getting non-existent user returns 404."""
        import uuid
        fake_id = str(uuid.uuid4())
        r = await client.get(f"{client.base_url}/api/v1/public/auth/users/{fake_id}")
        assert r.status_code == 404, r.text