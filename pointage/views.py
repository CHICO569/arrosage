# pointage/views.py

from datetime import timedelta
import json
import logging
import math

from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db.models import Count
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone

from .models import Arrosage, GroupeArrosage
from .utils import verifier_position_champ

logger = logging.getLogger(__name__)


def _parse_coordonnees(raw_lat, raw_lon):
    """Valide et convertit une paire (latitude, longitude) en flottants."""
    if raw_lat is None or raw_lon is None or raw_lat == '' or raw_lon == '':
        return None
    try:
        latitude = float(raw_lat)
        longitude = float(raw_lon)
    except (ValueError, TypeError):
        return None

    if not (math.isfinite(latitude) and math.isfinite(longitude)):
        return None
    if not (-90.0 <= latitude <= 90.0 and -180.0 <= longitude <= 180.0):
        return None
    if latitude == 0.0 and longitude == 0.0:
        return None
    return latitude, longitude


def _invalider_pour_depassement(arrosage, duree_max):
    """Clôture et invalide un arrosage ayant dépassé la durée maximale."""
    arrosage.heure_fin = timezone.now()
    arrosage.calculer_duree()
    arrosage.statut = 'invalide'
    arrosage.commentaire = (
        f"Durée maximale dépassée ({arrosage.duree_minutes} min > {duree_max} min)"
    )
    arrosage.save()


def _verifier_gps_post(request, message_hors_rayon):
    """Extrait la position GPS d'un POST et vérifie qu'elle est dans le rayon du champ."""
    coords = _parse_coordonnees(
        request.POST.get('latitude'),
        request.POST.get('longitude'),
    )
    if coords is None:
        messages.error(
            request,
            "Position GPS non disponible. Veuillez autoriser la géolocalisation.",
        )
        return None

    latitude, longitude = coords
    dans_rayon, distance = verifier_position_champ(latitude, longitude)
    if not dans_rayon:
        rayon_max = getattr(settings, 'CHAMP_RAYON_METRES', 200)
        messages.error(
            request,
            f"{message_hors_rayon} Distance : {distance}m (maximum {rayon_max}m)",
        )
        return None

    return latitude, longitude


def verifier_gps_view(request):
    """Vue pour vérifier la position GPS avant d'afficher le formulaire."""
    rayon_max = getattr(settings, 'CHAMP_RAYON_METRES', 200)

    if request.method == 'POST':
        try:
            data = json.loads(request.body)
        except json.JSONDecodeError:
            return JsonResponse(
                {'success': False, 'message': 'Requête JSON invalide.'},
                status=400,
            )

        coords = _parse_coordonnees(data.get('latitude'), data.get('longitude'))
        if coords is None:
            return JsonResponse(
                {'success': False, 'message': 'Coordonnées GPS invalides ou absentes.'},
                status=400,
            )

        latitude, longitude = coords
        dans_rayon, distance = verifier_position_champ(latitude, longitude)
        logger.debug(
            "GPS check lat=%s lon=%s distance=%sm dans_rayon=%s",
            latitude,
            longitude,
            distance,
            dans_rayon,
        )

        if dans_rayon:
            request.session['latitude'] = latitude
            request.session['longitude'] = longitude
            return JsonResponse({
                'success': True,
                'message': f'Position validée ! Distance : {distance}m',
                'redirect_url': '/pointage/formulaire/',
            })

        return JsonResponse({
            'success': False,
            'message': f'Vous êtes trop éloigné du champ ! Distance : {distance}m (maximum {rayon_max}m)',
            'distance': distance,
        })

    return render(request, 'pointage/verifier_gps.html', {'rayon_max': rayon_max})


@login_required
def formulaire_arrosage_view(request):
    """Formulaire principal de pointage."""
    duree_min = getattr(settings, 'DUREE_MINIMALE_ARROSAGE', 15)
    duree_max = getattr(settings, 'DUREE_MAXIMALE_ARROSAGE', 25)
    rayon_max = getattr(settings, 'CHAMP_RAYON_METRES', 200)

    arrosage_en_cours = Arrosage.objects.filter(
        utilisateur=request.user,
        statut='en_cours',
    ).first()

    if arrosage_en_cours:
        duree_actuelle = timezone.now() - arrosage_en_cours.heure_debut
        if duree_actuelle > timedelta(minutes=duree_max):
            _invalider_pour_depassement(arrosage_en_cours, duree_max)
            messages.error(
                request,
                f"❌ Arrosage invalide ! La durée maximale de {duree_max} minutes a été dépassée. "
                f"Durée enregistrée : {arrosage_en_cours.duree_minutes} minutes.",
            )
            arrosage_en_cours = None

    if request.method == 'POST':
        action = request.POST.get('action')

        if action == 'demarrer':
            if arrosage_en_cours:
                messages.warning(request, "Vous avez déjà un arrosage en cours !")
                return redirect('formulaire_arrosage')

            groupe_id = request.POST.get('groupe')
            if not groupe_id or not str(groupe_id).isdigit():
                messages.error(request, "Veuillez sélectionner un groupe d'arrosage valide.")
                return redirect('formulaire_arrosage')
            groupe = get_object_or_404(GroupeArrosage, id=int(groupe_id))

            coords = _verifier_gps_post(request, "Vous êtes trop éloigné du champ !")
            if coords is None:
                return redirect('formulaire_arrosage')

            latitude, longitude = coords
            arrosage = Arrosage.objects.create(
                utilisateur=request.user,
                groupe=groupe,
                heure_debut=timezone.now(),
                latitude_debut=latitude,
                longitude_debut=longitude,
                statut='en_cours',
            )

            heure_locale = timezone.localtime(arrosage.heure_debut).strftime('%H:%M')
            messages.success(
                request,
                f"✅ Arrosage démarré pour {groupe.nom} à {heure_locale}. "
                f"Durée valide : {duree_min}-{duree_max} minutes.",
            )
            return redirect('formulaire_arrosage')

        if action == 'terminer':
            if not arrosage_en_cours:
                messages.error(request, "Aucun arrosage en cours à terminer !")
                return redirect('formulaire_arrosage')

            duree_actuelle = timezone.now() - arrosage_en_cours.heure_debut
            duree_minutes = int(duree_actuelle.total_seconds() / 60)

            if duree_actuelle > timedelta(minutes=duree_max):
                _invalider_pour_depassement(arrosage_en_cours, duree_max)
                messages.error(
                    request,
                    f"❌ Arrosage invalide ! Vous avez dépassé la durée maximale de {duree_max} minutes. "
                    f"Durée : {arrosage_en_cours.duree_minutes} minutes. Veuillez reprendre l'arrosage.",
                )
                return redirect('formulaire_arrosage')

            if duree_minutes < duree_min:
                messages.error(
                    request,
                    f"⏳ Durée minimale non atteinte ! Vous devez arroser pendant au moins {duree_min} minutes. "
                    f"Durée actuelle : {duree_minutes} minutes.",
                )
                return redirect('formulaire_arrosage')

            coords = _verifier_gps_post(
                request,
                "Vous devez être au champ pour terminer l'arrosage !",
            )
            if coords is None:
                return redirect('formulaire_arrosage')

            latitude, longitude = coords
            arrosage_en_cours.heure_fin = timezone.now()
            arrosage_en_cours.latitude_fin = latitude
            arrosage_en_cours.longitude_fin = longitude
            arrosage_en_cours.calculer_duree()
            arrosage_en_cours.valider_arrosage()

            nom_complet = arrosage_en_cours.utilisateur.get_full_name() or arrosage_en_cours.utilisateur.username
            debut_local = timezone.localtime(arrosage_en_cours.heure_debut)
            fin_local = timezone.localtime(arrosage_en_cours.heure_fin)

            if arrosage_en_cours.statut == 'valide':
                message = (
                    f"✅ Arrosage terminé et validé !\n\n"
                    f"📋 Détails :\n"
                    f"- Groupe : {arrosage_en_cours.groupe.nom}\n"
                    f"- Date : {debut_local.strftime('%d/%m/%Y')}\n"
                    f"- Personne : {nom_complet}\n"
                    f"- Heure début : {debut_local.strftime('%H:%M')}\n"
                    f"- Heure fin : {fin_local.strftime('%H:%M')}\n"
                    f"- Durée : {arrosage_en_cours.duree_minutes} minutes"
                )
                messages.success(request, message)
            else:
                message = (
                    f"⚠️ Arrosage terminé mais invalidé !\n\n"
                    f"📋 Détails :\n"
                    f"- Groupe : {arrosage_en_cours.groupe.nom}\n"
                    f"- Date : {debut_local.strftime('%d/%m/%Y')}\n"
                    f"- Personne : {nom_complet}\n"
                    f"- Heure début : {debut_local.strftime('%H:%M')}\n"
                    f"- Heure fin : {fin_local.strftime('%H:%M')}\n"
                    f"- Durée : {arrosage_en_cours.duree_minutes} minutes\n"
                    f"- Raison : {arrosage_en_cours.commentaire}"
                )
                messages.warning(request, message)

            return redirect('historique_arrosages')

        if action == 'annuler':
            if arrosage_en_cours:
                arrosage_en_cours.heure_fin = timezone.now()
                arrosage_en_cours.calculer_duree()
                arrosage_en_cours.statut = 'invalide'
                arrosage_en_cours.commentaire = (
                    f"Arrosage annulé - durée maximale dépassée ({arrosage_en_cours.duree_minutes} min > {duree_max} min)"
                )
                arrosage_en_cours.save()

                messages.warning(
                    request,
                    f"⚠️ Arrosage invalidé et annulé. Durée : {arrosage_en_cours.duree_minutes} minutes. "
                    f"Vous pouvez maintenant démarrer un nouvel arrosage.",
                )

            return redirect('formulaire_arrosage')

    groupes = GroupeArrosage.objects.all()
    context = {
        'groupes': groupes,
        'arrosage_en_cours': arrosage_en_cours,
        'duree_min': duree_min,
        'duree_max': duree_max,
        'rayon_max': rayon_max,
    }
    return render(request, 'pointage/formulaire_arrosage.html', context)


@login_required
def historique_arrosages_view(request):
    """Affiche l'historique des arrosages de l'utilisateur."""
    arrosages = (
        Arrosage.objects.filter(utilisateur=request.user)
        .select_related('groupe')
        .order_by('-heure_debut')
    )
    context = {
        'arrosages': arrosages,
        'total_arrosages': arrosages.count(),
        'arrosages_valides': arrosages.filter(statut='valide').count(),
        'arrosages_invalides': arrosages.filter(statut='invalide').count(),
        'arrosages_en_cours': arrosages.filter(statut='en_cours').count(),
    }
    return render(request, 'pointage/historique.html', context)


@login_required
def tableau_bord_view(request):
    """Tableau de bord administrateur (statistiques)."""
    if not request.user.is_staff:
        messages.error(request, "Accès réservé aux administrateurs")
        return redirect('formulaire_arrosage')

    arrosages = Arrosage.objects.select_related('utilisateur', 'groupe').order_by('-heure_debut')
    groupes = GroupeArrosage.objects.annotate(nb_arrosages=Count('arrosages'))

    context = {
        'arrosages': arrosages[:50],
        'groupes': groupes,
        'total_arrosages': arrosages.count(),
        'arrosages_valides': arrosages.filter(statut='valide').count(),
        'arrosages_invalides': arrosages.filter(statut='invalide').count(),
        'arrosages_en_cours': arrosages.filter(statut='en_cours').count(),
    }
    return render(request, 'pointage/tableau_bord.html', context)
