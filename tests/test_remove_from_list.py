from odoo.tests.common import TransactionCase, tagged


@tagged('post_install', '-at_install')
class TestRemoveFromMusicianList(TransactionCase):

    def test_remove_keeps_contact(self):
        P = self.env['res.partner']
        person = P.create({'name': 'Test Fiddler', 'is_musician': True})
        band = P.create({'name': 'Test Strings', 'is_company': True, 'is_band': True})
        (person | band).action_elks_remove_from_musicians()
        self.assertTrue(person.exists() and band.exists())
        self.assertFalse(person.is_musician or band.is_band)
        self.assertNotIn(person, P.search([('is_musician', '=', True)]))
        self.assertIn('Removed from the Musicians list', person.message_ids[0].body)
        action = self.env.ref('elksmusicians.action_server_remove_from_musicians')
        person.is_musician = True
        action.with_context(active_model='res.partner', active_ids=person.ids, active_id=person.id).run()
        self.assertFalse(person.is_musician)
