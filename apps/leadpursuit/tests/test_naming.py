from services.naming import resume_filename, safe_name


def test_safe_name_strips_punctuation_and_collapses_separators():
    assert safe_name("Omkar Jahagirdar") == "Omkar_Jahagirdar"
    assert safe_name("Stripe, Inc.") == "Stripe_Inc"
    assert safe_name("  spaced  out  ") == "spaced_out"
    assert safe_name("") == ""


def test_resume_filename_for_sending_has_no_company():
    assert resume_filename("Omkar Jahagirdar") == "Omkar_Jahagirdar.pdf"
    assert resume_filename("Omkar Jahagirdar", company_name=None) == "Omkar_Jahagirdar.pdf"


def test_resume_filename_for_saving_includes_the_company():
    assert resume_filename("Omkar Jahagirdar", "PROS") == "Omkar_Jahagirdar_PROS.pdf"
    assert resume_filename("Omkar Jahagirdar", "Stripe, Inc.") == "Omkar_Jahagirdar_Stripe_Inc.pdf"


def test_resume_filename_falls_back_when_name_is_blank():
    assert resume_filename("", "Acme") == "Resume_Acme.pdf"
    assert resume_filename(None) == "Resume.pdf"
