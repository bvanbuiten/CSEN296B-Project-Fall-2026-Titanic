# titanic/sanitize.py
def escape_markup(text):
    '''
    Neutralize anything that would open or close a delimiter tag in a prompt.
    '''
    return (str('' if text is None else text).replace('&', '&amp;').replace('<', '&lt;').replace('>', '&gt;').replace('"', '&quot;'))
