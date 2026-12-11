-- Destructive: export records and media before invoking this downgrade.
DROP TABLE public.drink_tracker_photo_cleanup;
DROP TABLE public.drink_tracker_photos;
DROP TABLE public.drink_tracker_no_reactions;
DROP TABLE public.drink_tracker_reaction_drinks;
DROP TABLE public.drink_tracker_reactions;
DROP TABLE public.drink_tracker_drinks;
