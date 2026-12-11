import unittest
from dataclasses import replace
from email_agent.domain.mail_understanding import Fact, Understanding, organize, CategoryCandidate, propose_category


def fact(value, source='literal', accepted=True):
    return Fact(value, source, accepted)


class OrganizationTests(unittest.TestCase):
    def mail(self, **fields):
        return Understanding('personal', 'm1', 'content-version', complete=True, **fields)

    def test_bill_service_document_and_payment_are_independent(self):
        for service in ('electricity', 'water', 'internet'):
            decision = organize(self.mail(primary=fact('finance'), document=fact('invoice'),
                                          payment=fact('unpaid'), service=fact(service)))
            self.assertEqual((decision.primary, decision.document, decision.outcome, decision.topic),
                             ('finance', 'invoice', 'unpaid', service))

    def test_vendor_never_creates_a_primary_or_changes_a_receipt(self):
        for vendor in ('Steam', 'Microsoft', 'Unknown company'):
            result = organize(self.mail(primary=fact('finance'), document=fact('receipt'), entity=fact(vendor)))
            self.assertEqual((result.primary, result.document, result.payment), ('finance', 'receipt', 'unknown'))

    def test_pickup_code_requires_an_accepted_pickup_outcome(self):
        mail = self.mail(primary=fact('shopping'), document=fact('receipt'),
                         outcome=fact('pickup'), pickup_code=fact('ABC123'))
        self.assertEqual(organize(mail).pickup_code, 'ABC123')
        self.assertEqual(organize(mail).topic, 'pickup_with_code')
        for state in ('delivered', 'unknown', 'not_delivered'):
            self.assertIsNone(organize(replace(mail, outcome=fact(state))).pickup_code)

    def test_unqualified_fields_cannot_hide_a_qualified_primary(self):
        result = organize(self.mail(primary=fact('shopping', 'model'),
                                   outcome=fact('delivered', 'model', False)))
        self.assertEqual(result.primary, 'shopping')
        self.assertEqual(result.outcome, 'unknown')
        self.assertEqual(result.rejected_fields, ('outcome',))

    def test_incomplete_mail_is_not_understood(self):
        result = organize(replace(self.mail(primary=fact('finance')), complete=False))
        self.assertEqual(result.primary, 'other')

    def test_manual_primary_survives_missing_body(self):
        mail=replace(self.mail(primary=fact('finance', 'manual')), complete=False)
        self.assertEqual(organize(mail).primary, 'finance')
        self.assertEqual(organize(mail).document, 'unknown')

    def test_internal_dimensions_do_not_propose_sidebar_categories(self):
        messages = tuple(replace(self.mail(primary=fact('other')), message_id=str(i)) for i in range(3))
        for kind in ('entity', 'document', 'workflow', 'unknown'):
            self.assertIsNone(propose_category(CategoryCandidate('Useful label', 'Evidence', kind, None, True), messages))

    def test_domain_proposal_is_account_scoped_and_never_publication(self):
        messages = tuple(replace(self.mail(primary=fact('other')), message_id=str(i)) for i in range(3))
        candidate = CategoryCandidate('Community projects', 'Independent collaborative community projects', 'domain', None, True)
        self.assertTrue(propose_category(candidate, messages)['requires_approval'])
        self.assertIsNone(propose_category(candidate, messages[:1]))
        self.assertIsNone(propose_category(replace(candidate, existing_category='notifications'), messages))
        self.assertIsNone(propose_category(candidate, messages[:2]+(replace(messages[2], account='university'),)))

    def test_already_classified_mail_does_not_establish_a_missing_root(self):
        messages = tuple(replace(self.mail(primary=fact('security')), message_id=str(i)) for i in range(3))
        self.assertIsNone(propose_category(CategoryCandidate('Microsoft codes', 'Authentication messages', 'domain', None, True), messages))

if __name__ == '__main__':
    unittest.main()
