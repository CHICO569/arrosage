from datetime import timedelta
import json

from django.conf import settings
from django.contrib.auth.models import User
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from .models import Arrosage, GroupeArrosage
from .utils import verifier_position_champ


class UtilsGPSTests(TestCase):
    def test_position_au_centre_est_valide(self):
        dans_rayon, distance = verifier_position_champ(
            settings.CHAMP_LATITUDE,
            settings.CHAMP_LONGITUDE,
        )
        self.assertTrue(dans_rayon)
        self.assertEqual(distance, 0.0)

    def test_position_eloignee_est_refusee(self):
        dans_rayon, distance = verifier_position_champ(
            settings.CHAMP_LATITUDE + 0.05,
            settings.CHAMP_LONGITUDE + 0.05,
        )
        self.assertFalse(dans_rayon)
        self.assertGreater(distance, settings.CHAMP_RAYON_METRES)


class PointageViewsTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(username='ouvrier', password='TestPassword123!')
        self.staff = User.objects.create_user(
            username='admin_champ',
            password='TestPassword123!',
            is_staff=True,
        )
        self.groupe = GroupeArrosage.objects.create(nom='Groupe Lundi', description='Test')
        self.lat = settings.CHAMP_LATITUDE
        self.lon = settings.CHAMP_LONGITUDE

    def test_verifier_gps_post_valide_et_invalide(self):
        res_ok = self.client.post(
            reverse('verifier_gps'),
            data=json.dumps({'latitude': self.lat, 'longitude': self.lon}),
            content_type='application/json',
        )
        self.assertEqual(res_ok.status_code, 200)
        self.assertTrue(res_ok.json()['success'])

        res_far = self.client.post(
            reverse('verifier_gps'),
            data=json.dumps({'latitude': self.lat + 0.05, 'longitude': self.lon}),
            content_type='application/json',
        )
        self.assertEqual(res_far.status_code, 200)
        self.assertFalse(res_far.json()['success'])

        res_bad = self.client.post(
            reverse('verifier_gps'),
            data='not-json',
            content_type='application/json',
        )
        self.assertEqual(res_bad.status_code, 400)
        self.assertFalse(res_bad.json()['success'])

    def test_formulaire_requiert_connexion(self):
        response = self.client.get(reverse('formulaire_arrosage'))
        self.assertEqual(response.status_code, 302)
        self.assertIn('/accounts/login/', response.url)

    def test_workflow_demarrer_et_terminer_arrosage_valide(self):
        self.client.force_login(self.user)

        res_start = self.client.post(
            reverse('formulaire_arrosage'),
            {
                'action': 'demarrer',
                'groupe': self.groupe.id,
                'latitude': self.lat,
                'longitude': self.lon,
            },
        )
        self.assertEqual(res_start.status_code, 302)
        arrosage = Arrosage.objects.get(utilisateur=self.user)
        self.assertEqual(arrosage.statut, 'en_cours')

        # Tentative avant 15 min -> reste en_cours
        res_early = self.client.post(
            reverse('formulaire_arrosage'),
            {
                'action': 'terminer',
                'latitude': self.lat,
                'longitude': self.lon,
            },
        )
        self.assertEqual(res_early.status_code, 302)
        arrosage.refresh_from_db()
        self.assertEqual(arrosage.statut, 'en_cours')

        # Simuler 18 minutes écoulées -> validation
        arrosage.heure_debut = timezone.now() - timedelta(minutes=18)
        arrosage.save()

        res_end = self.client.post(
            reverse('formulaire_arrosage'),
            {
                'action': 'terminer',
                'latitude': self.lat,
                'longitude': self.lon,
            },
        )
        self.assertRedirects(res_end, reverse('historique_arrosages'))
        arrosage.refresh_from_db()
        self.assertEqual(arrosage.statut, 'valide')
        self.assertEqual(arrosage.duree_minutes, 18)

    def test_depassement_duree_maximale_invalide_automatiquement(self):
        self.client.force_login(self.user)
        arrosage = Arrosage.objects.create(
            utilisateur=self.user,
            groupe=self.groupe,
            heure_debut=timezone.now() - timedelta(minutes=30),
            latitude_debut=self.lat,
            longitude_debut=self.lon,
            statut='en_cours',
        )

        res = self.client.get(reverse('formulaire_arrosage'))
        self.assertEqual(res.status_code, 200)
        arrosage.refresh_from_db()
        self.assertEqual(arrosage.statut, 'invalide')
        self.assertIsNone(res.context['arrosage_en_cours'])

    def test_historique_compteurs_exacts(self):
        self.client.force_login(self.user)
        now = timezone.now()
        Arrosage.objects.create(
            utilisateur=self.user,
            groupe=self.groupe,
            heure_debut=now - timedelta(hours=2),
            heure_fin=now - timedelta(hours=1, minutes=42),
            duree_minutes=18,
            latitude_debut=self.lat,
            longitude_debut=self.lon,
            statut='valide',
        )
        Arrosage.objects.create(
            utilisateur=self.user,
            groupe=self.groupe,
            heure_debut=now - timedelta(hours=1),
            heure_fin=now - timedelta(minutes=25),
            duree_minutes=35,
            latitude_debut=self.lat,
            longitude_debut=self.lon,
            statut='invalide',
        )

        res = self.client.get(reverse('historique_arrosages'))
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.context['total_arrosages'], 2)
        self.assertEqual(res.context['arrosages_valides'], 1)
        self.assertEqual(res.context['arrosages_invalides'], 1)

    def test_tableau_bord_acces_staff_uniquement(self):
        self.client.force_login(self.user)
        res_user = self.client.get(reverse('tableau_bord'))
        self.assertRedirects(res_user, reverse('formulaire_arrosage'))

        self.client.force_login(self.staff)
        res_staff = self.client.get(reverse('tableau_bord'))
        self.assertEqual(res_staff.status_code, 200)

    def test_deconnexion_post_fonctionne(self):
        self.client.force_login(self.user)
        res_post = self.client.post(reverse('logout'))
        self.assertEqual(res_post.status_code, 200)
        self.assertFalse(res_post.wsgi_request.user.is_authenticated)
