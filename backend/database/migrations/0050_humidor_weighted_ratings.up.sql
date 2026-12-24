ALTER TABLE public.humidor_smokes
 ADD COLUMN score_100 numeric(5,2),
 ADD COLUMN appearance numeric(3,1),
 ADD COLUMN construction numeric(3,1),
 ADD COLUMN draw numeric(3,1),
 ADD COLUMN burn numeric(3,1),
 ADD COLUMN flavor numeric(3,1),
 ADD COLUMN overall_experience numeric(3,1);

ALTER TABLE public.humidor_smokes
 ADD CONSTRAINT humidor_smokes_weighted_rating_ck CHECK (
   (score_100 IS NULL AND appearance IS NULL AND construction IS NULL AND draw IS NULL
    AND burn IS NULL AND flavor IS NULL AND overall_experience IS NULL)
   OR
   (score_100 IS NOT NULL
    AND appearance IS NOT NULL AND construction IS NOT NULL AND draw IS NOT NULL
    AND burn IS NOT NULL AND flavor IS NOT NULL AND overall_experience IS NOT NULL
    AND appearance BETWEEN 0 AND 10 AND appearance * 2 = trunc(appearance * 2)
    AND construction BETWEEN 0 AND 10 AND construction * 2 = trunc(construction * 2)
    AND draw BETWEEN 0 AND 10 AND draw * 2 = trunc(draw * 2)
    AND burn BETWEEN 0 AND 10 AND burn * 2 = trunc(burn * 2)
    AND flavor BETWEEN 0 AND 10 AND flavor * 2 = trunc(flavor * 2)
    AND overall_experience BETWEEN 0 AND 10 AND overall_experience * 2 = trunc(overall_experience * 2)
    AND score_100 = appearance + construction + draw * 1.5 + burn * 1.5
                    + flavor * 3 + overall_experience * 2)
 );
