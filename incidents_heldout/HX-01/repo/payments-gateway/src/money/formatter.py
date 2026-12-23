class MoneyFormatter:
    @staticmethod
    def display(amount_minor: int, currency: str) -> str:
        """Human readable amount used on receipts."""
        return f"{amount_minor} {currency}"
