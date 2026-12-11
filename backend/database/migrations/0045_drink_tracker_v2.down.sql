-- Destructive: V2 data and photos cannot be restored by this downgrade.
DROP TABLE public.drink_tracker_v2_photo_cleanup;
DROP TABLE public.drink_tracker_v2_photos;
DROP TABLE public.drink_tracker_assessments;
DROP TABLE public.drink_tracker_reaction_consumptions;
DROP TABLE public.drink_tracker_reaction_symptoms;
DROP TABLE public.drink_tracker_v2_reactions;
DROP TABLE public.drink_tracker_symptoms;
DROP TABLE public.drink_tracker_consumptions;
DROP TABLE public.drink_tracker_catalog_drinks;
