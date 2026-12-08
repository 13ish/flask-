import base64
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec


def generate_keys():
    private_key = ec.generate_private_key(ec.SECP256R1())
    private_pem = private_key.private_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PrivateFormat.PKCS8,
        encryption_algorithm=serialization.NoEncryption(),
    ).decode("ascii")
    public_bytes = private_key.public_key().public_bytes(
        encoding=serialization.Encoding.X962,
        format=serialization.PublicFormat.UncompressedPoint,
    )
    public_key = base64.urlsafe_b64encode(public_bytes).rstrip(b"=").decode("ascii")
    return private_pem, public_key


def main():
    private_pem, public_key = generate_keys()
    print("Store these values in your hosting provider's secret settings, not in Git:")
    print("VAPID_PRIVATE_KEY=")
    print(private_pem, end="")
    print(f"VAPID_PUBLIC_KEY={public_key}")
    print("VAPID_CLAIMS_EMAIL=mailto:<your-support-email>")


if __name__ == "__main__":
    main()
