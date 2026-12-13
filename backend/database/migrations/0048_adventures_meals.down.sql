-- Destructive recovery only: removes all meal plans, libraries and grocery state.
DROP TABLE public.adventures_grocery_items;
DROP TABLE public.adventures_planned_ingredients;
DROP TABLE public.adventures_planned_meals;
DROP TABLE public.adventures_meal_slots;
DROP TABLE public.adventures_meal_ingredients;
DROP TABLE public.adventures_meals;
DROP TABLE public.adventures_ingredients;
