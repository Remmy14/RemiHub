LOCK TABLE public.humidor_smokes IN ACCESS EXCLUSIVE MODE;
ALTER TABLE public.humidor_smokes
 ADD CONSTRAINT humidor_smokes_no_weighted_scores_on_downgrade CHECK (score_100 IS NULL);
ALTER TABLE public.humidor_smokes
 DROP CONSTRAINT humidor_smokes_weighted_rating_ck,
 DROP COLUMN score_100,
 DROP COLUMN appearance,
 DROP COLUMN construction,
 DROP COLUMN draw,
 DROP COLUMN burn,
 DROP COLUMN flavor,
 DROP COLUMN overall_experience;
